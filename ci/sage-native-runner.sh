#!/usr/bin/env bash
set -euo pipefail

state="${RUNNER_TEMP:?}/ai-review-ci-sage"
docker=/usr/bin/docker
prep="ai-review-ci-sage-prepared"
caller="ai-review-ci-sage-caller"
runtime_ref="docker.io/library/ai-review-ci-sage-native-runtime:prepared"

copy_runtime() {
    local source=$1 destination=$2
    "$docker" exec "$prep" mkdir -p "$(dirname "$destination")"
    "$docker" cp "$source" "$prep:$destination"
}

prepare() {
    local infra=$1
    mkdir -m700 "$state"
    mkdir -m755 "$state/endpoint" "$state/caller-home"
    mkdir -m700 "$state/scratch" "$state/rootfs" "$state/broker"
    cp "$infra"/tool-artifacts/scripts/aislop_{gate,build_bridge,build_host,build_image,build_snapshot}.py "$state/broker/"
    cp "$infra/ci/sage-native-runner.sh" "$state/runner"
    chmod 700 "$state/runner"
    cp "$infra/ci/sage-run-step.py" "$state/run-step.py"
    git clone --local --no-hardlinks --no-checkout "$infra" "$state/caller-home/ai-review-ci"
    git -C "$state/caller-home/ai-review-ci" checkout --detach "$(git -C "$infra" rev-parse HEAD)"
    git -C "$state/caller-home/ai-review-ci" remote set-url origin "$(git -C "$infra" remote get-url origin)"
    df -h "$state" /var/lib/docker
    "$docker" pull ghcr.io/dzackgarza/sage:develop
    df -h "$state" /var/lib/docker
    local image image_path python_prefix
    image=$("$docker" image inspect --format '{{.Id}}' ghcr.io/dzackgarza/sage:develop)
    image_path=$("$docker" image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$image" | sed -n 's/^PATH=//p')
    python_prefix="${pythonLocation:-/opt/ai-review-ci/python}"
    "$docker" create --name "$prep" --entrypoint /bin/bash \
        --mount "type=bind,src=$state/caller-home,dst=$state/caller-home" \
        --env "HOME=$state/caller-home" \
        --env "PATH=/opt/ai-review-ci/bin:/opt/ai-review-ci/node/bin:$python_prefix/bin:$image_path" \
        --env UV_PYTHON_INSTALL_DIR=/opt/ai-review-ci/managed-python \
        "$image" -c 'exec sleep infinity'
    "$docker" start "$prep"
    copy_runtime "$(realpath "$(command -v uv)")" /opt/ai-review-ci/bin/uv
    if [[ -n "${pythonLocation:-}" ]]; then
        copy_runtime "$python_prefix" "$python_prefix"
    else
        "$docker" exec "$prep" uv python install 3.14
    fi
    "$docker" exec "$prep" bash -ec 'ln -s "$(readlink -f "$(uv python find --no-project --no-config 3.14)")" /opt/ai-review-ci/bin/python'
    copy_runtime "$(realpath "$(command -v just)")" /opt/ai-review-ci/bin/just
    copy_runtime "$state/run-step.py" /opt/ai-review-ci/run-step.py
    "$docker" exec "$prep" mkdir -p "$GITHUB_WORKSPACE" "$RUNNER_TEMP"
    if [[ -n "${GITHUB_EVENT_PATH:-}" ]]; then
        copy_runtime "$GITHUB_EVENT_PATH" "$RUNNER_TEMP/event.json"
    fi
    "$docker" exec "$prep" python -c 'import sys; assert sys.version_info[:2] == (3, 14)'
    printf '%s\n' "$prep" > "$state/active"
}


prepare_actions() {
    local source=$state/action-sources tree=$state/action-tree name url ref
    mkdir -m700 "$source" "$tree"
    for name in cache upload-artifact; do
        case "$name" in
            cache) ref=55cc8345863c7cc4c66a329aec7e433d2d1c52a9 ;;
            upload-artifact) ref=ea165f8d65b6e75b540449e92b4886f43607fa02 ;;
        esac
        url="https://github.com/actions/$name.git"
        git init --quiet "$source/$name"
        git -C "$source/$name" fetch --quiet --no-tags --depth 1 "$url" "$ref"
        test "$(git -C "$source/$name" rev-parse FETCH_HEAD)" = "$ref"
        mkdir "$tree/$name"
        case "$name" in
            cache) git -C "$source/$name" archive "$ref" dist/restore-only dist/save-only | tar -xf - -C "$tree/$name" ;;
            upload-artifact) git -C "$source/$name" archive "$ref" dist/upload | tar -xf - -C "$tree/$name" ;;
        esac
    done
    copy_runtime "$tree" /opt/ai-review-ci/actions
}

containerd_runtime() {
    local address namespace snapshotter
    read -r address namespace snapshotter < <("$docker" info --format '{{.Containerd.Address}} {{.Containerd.Namespaces.Containers}} {{.Driver}}')
    sudo -n test -S "$address"
    test -n "$namespace"
    test -n "$snapshotter"
    sudo -n /usr/bin/ctr --address "$address" --namespace "$namespace" images "$1" --snapshotter "$snapshotter" "${@:2}"
}

mount_runtime() {
    local ref=$1 target=$2
    containerd_runtime mount "$ref" "$target"
    sudo -n mount --make-private "$target"
    sudo -n mount -o remount,bind,ro,nodev,nosuid "$target"
    test "$(findmnt --noheadings --mountpoint "$target" --submounts --output TARGET)" = "$target"
    local options
    options=$(findmnt --noheadings --mountpoint "$target" --output VFS-OPTIONS)
    [[ ",$options," == *,ro,* && ",$options," == *,nodev,* && ",$options," == *,nosuid,* ]]
}

unmount_runtime() {
    containerd_runtime unmount --rm "$1"
}

freeze() {
    if command -v bun >/dev/null; then
        copy_runtime "$(realpath "$(command -v bun)")" /opt/ai-review-ci/bin/bun
        "$docker" exec "$prep" ln -sf bun /opt/ai-review-ci/bin/bunx
    fi
    local node_prefix
    node_prefix=$(dirname "$(dirname "$(realpath "$(command -v node)")")")
    copy_runtime "$node_prefix" /opt/ai-review-ci/node
    if [[ "${QC_PROFILE:-}" == sage ]]; then
        local rust_prefix
        rust_prefix=$(dirname "$(dirname "$(rustup which --toolchain 1.88.0 rustc)")")
        copy_runtime "$rust_prefix" /opt/ai-review-ci/rust
        "$docker" exec "$prep" bash -c 'for exe in cargo rustc rustdoc rustfmt clippy-driver cargo-clippy cargo-fmt; do if [ -x "/opt/ai-review-ci/rust/bin/$exe" ]; then ln -sf "/opt/ai-review-ci/rust/bin/$exe" "/opt/ai-review-ci/bin/$exe"; fi; done'
    fi
    local python image marker expected actual
    python=$("$docker" exec "$prep" bash -ec 'uv venv --no-project --no-config --python 3.14 /tmp/ai-review-ci-native-env >&2; readlink -f /tmp/ai-review-ci-native-env/bin/python')
    "$docker" exec "$prep" rm -rf /tmp/ai-review-ci-native-env
    df -h "$state" /var/lib/docker
    "$docker" system df
    image=$("$docker" commit "$prep" "$runtime_ref")
    test "$("$docker" image inspect --format '{{.Id}}' "$runtime_ref")" = "$image"
    df -h "$state" /var/lib/docker
    printf '%s\n' "$image" > "$state/image"
    marker=$(mktemp "$state/caller-home/rootfs-mount-control.XXXXXXXX")
    "$docker" exec "$prep" test -f "$marker"
    expected=$("$docker" exec "$prep" sha256sum "$python" /opt/ai-review-ci/bin/uv | cut -d' ' -f1)
    "$docker" rm -f "$prep"
    df -h "$state"
    mount_runtime "$runtime_ref" "$state/rootfs"
    test ! -e "$state/rootfs$marker"
    rm "$marker"
    actual=$(sha256sum "$state/rootfs$python" "$state/rootfs/opt/ai-review-ci/bin/uv" | cut -d' ' -f1)
    test "$expected" = "$actual"
    df -h "$state"
    "$docker" create --name "$caller" --entrypoint /bin/bash \
        --mount "type=bind,src=$GITHUB_WORKSPACE,dst=$GITHUB_WORKSPACE" \
        --mount "type=bind,src=$state/caller-home,dst=$state/caller-home" \
        --mount "type=bind,src=$state/endpoint,dst=/run/ai-review-ci,readonly" \
        --workdir "$GITHUB_WORKSPACE" "$image" -c 'exec sleep infinity'
    "$docker" inspect "$caller" | python -c '
import json, sys
container, = json.load(sys.stdin)
host = container["HostConfig"]
assert container["Image"] == sys.argv[1]
assert not host["Privileged"] and not host.get("CapAdd") and not host.get("SecurityOpt")
assert host["NetworkMode"] != "host" and host["PidMode"] != "host"
mounts = {mount["Destination"]: mount for mount in container["Mounts"]}
assert not {"/run/docker.sock", "/var/run/docker.sock"} & mounts.keys()
endpoint = mounts["/run/ai-review-ci"]
assert endpoint["Type"] == "bind" and not endpoint["RW"]
assert endpoint["Source"] == sys.argv[2]
' "$image" "$state/endpoint"
    "$docker" start "$caller"
    uv venv --no-project --no-config --python 3.14 "$state/broker-venv"
    uv pip install --python "$state/broker-venv/bin/python" packaging tomli-w
    mkdir -m700 "$state/network"
    "$docker" cp "$caller:/etc/resolv.conf" "$state/network/resolv.conf"
    "$docker" cp "$caller:/etc/hosts" "$state/network/hosts"
    local caller_pid
    caller_pid=$("$docker" inspect --format '{{.State.Pid}}' "$caller")
    nohup sudo -n /usr/bin/nsenter --target "$caller_pid" --net -- \
        /usr/bin/setpriv --reuid "$(id -u)" --regid "$(id -g)" --clear-groups \
        /usr/bin/env -i PATH=/usr/bin:/bin HOME="$state" \
        /bin/bash -c 'echo "$$" > "$1"; shift; exec "$@"' _ "$state/broker.pid" \
        "$state/broker-venv/bin/python" "$state/broker/aislop_build_host.py" \
        --endpoint-directory "$state/endpoint" --scratch-root "$state/scratch" \
        --image-rootfs "$state/rootfs" --image-python "$python" --image-uv /opt/ai-review-ci/bin/uv \
        --image-network-directory "$state/network" \
        > "$state/broker.log" 2>&1 < /dev/null &
    local launcher=$!
    for ((i=0; i<300; i++)); do
        if [[ -S "$state/endpoint/native-build.sock" ]]; then
            printf '%s\n' "$caller" > "$state/active"
            return
        fi
        kill -0 "$launcher" || break
        sleep .1
    done
    cat "$state/broker.log" >&2
    return 1
}

run_step() {
    local mode=$1 script=$2 target status=0
    target=$(cat "$state/active")
    local args=(--env "QC_CALLER_RUNNER_TEMP=$RUNNER_TEMP") action_args=() name
    for name in GITHUB_WORKSPACE GITHUB_REPOSITORY GITHUB_REPOSITORY_OWNER GITHUB_REPOSITORY_ID \
        GITHUB_REF GITHUB_REF_NAME GITHUB_REF_TYPE GITHUB_SHA GITHUB_BASE_REF GITHUB_HEAD_REF \
        GITHUB_EVENT_NAME GITHUB_RUN_ID GITHUB_RUN_ATTEMPT GITHUB_RUN_NUMBER GITHUB_ACTOR \
        GITHUB_TRIGGERING_ACTOR GITHUB_SERVER_URL GITHUB_API_URL GITHUB_GRAPHQL_URL GITHUB_JOB \
        GITHUB_ACTIONS RUNNER_OS RUNNER_ARCH CI QC_TIER QC_PROFILE QC_ENFORCEMENT QC_SETUP_RECIPE \
        QC_INFRA_REF DIFF_COVER_BASE QC_SETUP_CACHE_PATHS QC_SETUP_CACHE_KEY_FILES QC_SETUP_CACHE_PERIOD; do
        if [[ -v "$name" ]]; then args+=(--env "$name"); fi
    done
    if [[ "$mode" == action ]]; then
        test "$target" = "$caller"
        test -n "${ACTIONS_RUNTIME_TOKEN:-}"
        for name in ACTIONS_RUNTIME_TOKEN ACTIONS_RUNTIME_URL ACTIONS_RESULTS_URL ACTIONS_CACHE_URL ACTIONS_CACHE_SERVICE_V2 ACTIONS_ARTIFACT_MAXIMUM_RETENTION_DAYS; do
            if [[ -v "$name" ]]; then args+=(--env "$name"); fi
        done
        args+=(--env "INPUT_PATH=${QC_ACTION_PATH:?}")
        case "$script" in
            cache-restore)
                args+=(--env "INPUT_KEY=${QC_ACTION_KEY:?}" --env "INPUT_RESTORE-KEYS=${QC_ACTION_RESTORE_KEYS:-}" --env INPUT_ENABLECROSSOSARCHIVE=false --env INPUT_FAIL-ON-CACHE-MISS=false --env INPUT_LOOKUP-ONLY=false)
                ;;
            cache-save)
                args+=(--env "INPUT_KEY=${QC_ACTION_KEY:?}" --env INPUT_ENABLECROSSOSARCHIVE=false)
                ;;
            artifact-upload)
                args+=(--env "INPUT_NAME=${QC_ACTION_NAME:-artifact}" --env "INPUT_IF-NO-FILES-FOUND=${QC_ACTION_IF_NO_FILES_FOUND:-warn}" --env "INPUT_INCLUDE-HIDDEN-FILES=${QC_ACTION_INCLUDE_HIDDEN_FILES:-false}" --env "INPUT_RETENTION-DAYS=${QC_ACTION_RETENTION_DAYS:-}" --env INPUT_COMPRESSION-LEVEL=6 --env INPUT_OVERWRITE=false)
                ;;
            *) exit 2 ;;
        esac
        action_args=("$script")
        script=/dev/null
    elif [[ -v GH_TOKEN ]]; then
        args+=(--env GH_TOKEN)
    fi
    "$docker" exec -i "${args[@]}" --workdir "$PWD" "$target" python /opt/ai-review-ci/run-step.py "${action_args[@]}" \
        < "$script" || status=$?
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
        "$docker" exec "$target" cat /opt/ai-review-ci/step-state/last-summary >> "$GITHUB_STEP_SUMMARY"
    fi
    if [[ "$mode" == outputs || "$mode" == action ]]; then
        "$docker" exec "$target" cat /opt/ai-review-ci/step-state/last-output >> "$GITHUB_OUTPUT"
    fi
    return "$status"
}

stop() {
    if [[ ! -d "$state" ]]; then return; fi
    if [[ -f "$state/broker.pid" ]]; then
        kill "$(cat "$state/broker.pid")" 2>/dev/null || true
    fi
    if [[ -f "$state/broker.log" ]]; then cat "$state/broker.log"; fi
    if mountpoint -q "$state/rootfs"; then unmount_runtime "$state/rootfs"; fi
    if [[ -d "$state/rootfs" ]]; then sudo rmdir "$state/rootfs"; fi
    "$docker" rm -f "$caller" "$prep" >/dev/null 2>&1 || true
    if [[ -f "$state/image" ]]; then "$docker" image rm "$runtime_ref" >/dev/null || true; fi
}

case "${1:-}" in
    prepare) prepare "$2" ;;
    prepare-actions) prepare_actions ;;
    freeze) freeze ;;
    mount-runtime) mount_runtime "$2" "$3" ;;
    unmount-runtime) unmount_runtime "$2" ;;
    run|outputs|action) run_step "$1" "$2" ;;
    stop) stop ;;
    *) exit 2 ;;
esac
