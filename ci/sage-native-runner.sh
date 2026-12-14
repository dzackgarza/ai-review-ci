#!/usr/bin/env bash
set -euo pipefail

state="${RUNNER_TEMP:?}/ai-review-ci-sage"
docker=/usr/bin/docker
prep="ai-review-ci-sage-prepared"
caller="ai-review-ci-sage-caller"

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
    "$docker" exec "$prep" mkdir -p "$GITHUB_WORKSPACE" /tmp/ai-review-ci-runner
    if [[ -n "${GITHUB_EVENT_PATH:-}" ]]; then
        copy_runtime "$GITHUB_EVENT_PATH" /tmp/ai-review-ci-runner/event.json
    fi
    "$docker" exec "$prep" python -c 'import sys; assert sys.version_info[:2] == (3, 14)'
    printf '%s\n' "$prep" > "$state/active"
}

pack_runtime() {
    mksquashfs - "$1" -tar -noappend -comp zstd -Xcompression-level 3 \
        -processors 2 -mem 256M -exit-on-error -no-progress \
        -root-mode 0755 -root-uid 0 -root-gid 0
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
    image=$("$docker" commit "$prep")
    df -h "$state" /var/lib/docker
    printf '%s\n' "$image" > "$state/image"
    marker=$(mktemp "$state/caller-home/rootfs-mount-control.XXXXXXXX")
    "$docker" exec "$prep" test -f "$marker"
    expected=$("$docker" exec "$prep" sha256sum "$python" /opt/ai-review-ci/bin/uv | cut -d' ' -f1)
    "$docker" rm -f "$prep"
    df -h "$state"
    "$docker" run --rm -i --read-only --network none --entrypoint /bin/bash "$image" -s -- "$python" "$marker" <<'RUNTIME_ARCHIVE' | pack_runtime "$state/rootfs.sqfs"
set -euo pipefail
python=$1 marker=$2
[[ "$python" == /* && "$python" == "$(readlink -f "$python")" ]]
test ! -e "$marker"
prefix=$(dirname "$(dirname "$python")")
case "$prefix" in /|/home|/root|/opt|/tmp|/run|/var) exit 1 ;; esac
paths=()
for path in /usr /bin /lib /lib64 /etc/ld.so.cache /etc/ssl/certs /etc/pki; do
    if [[ -e "$path" || -L "$path" ]]; then paths+=("${path#/}"); fi
done
case "$prefix" in /usr|/usr/*|/bin|/bin/*|/lib|/lib/*|/lib64|/lib64/*) ;; *) paths+=("${prefix#/}") ;; esac
paths+=(opt/ai-review-ci/bin/uv)
tar -C / -cf - "${paths[@]}"
RUNTIME_ARCHIVE
    du -h "$state/rootfs.sqfs"
    df -h "$state" /var/lib/docker
    sudo chown root:root "$state/rootfs.sqfs"
    sudo chmod 0444 "$state/rootfs.sqfs"
    sudo mount -t squashfs -o loop,ro,nodev,nosuid "$state/rootfs.sqfs" "$state/rootfs"
    sudo mount --make-private "$state/rootfs"
    test "$(findmnt --noheadings --mountpoint "$state/rootfs" --submounts --output TARGET)" = "$state/rootfs"
    test "$(findmnt --noheadings --mountpoint "$state/rootfs" --output FSTYPE)" = squashfs
    [[ ",$(findmnt --noheadings --mountpoint "$state/rootfs" --output VFS-OPTIONS)," == *,ro,* ]]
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
    local args=() name
    for name in GITHUB_WORKSPACE GITHUB_REPOSITORY GITHUB_REPOSITORY_OWNER GITHUB_REPOSITORY_ID \
        GITHUB_REF GITHUB_REF_NAME GITHUB_REF_TYPE GITHUB_SHA GITHUB_BASE_REF GITHUB_HEAD_REF \
        GITHUB_EVENT_NAME GITHUB_RUN_ID GITHUB_RUN_ATTEMPT GITHUB_RUN_NUMBER GITHUB_ACTOR \
        GITHUB_TRIGGERING_ACTOR GITHUB_SERVER_URL GITHUB_API_URL GITHUB_GRAPHQL_URL GITHUB_JOB \
        GITHUB_ACTIONS RUNNER_OS RUNNER_ARCH CI QC_TIER QC_PROFILE QC_ENFORCEMENT QC_SETUP_RECIPE \
        QC_INFRA_REF DIFF_COVER_BASE QC_SETUP_CACHE_PATHS QC_SETUP_CACHE_KEY_FILES QC_SETUP_CACHE_PERIOD GH_TOKEN; do
        if [[ -v "$name" ]]; then args+=(--env "$name"); fi
    done
    "$docker" exec -i "${args[@]}" --workdir "$PWD" "$target" python /opt/ai-review-ci/run-step.py \
        < "$script" || status=$?
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
        "$docker" exec "$target" cat /opt/ai-review-ci/step-state/last-summary >> "$GITHUB_STEP_SUMMARY"
    fi
    if [[ "$mode" == outputs ]]; then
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
    if mountpoint -q "$state/rootfs"; then sudo umount "$state/rootfs"; fi
    sudo rm -rf --one-file-system -- "$state/rootfs"
    sudo rm -f -- "$state/rootfs.sqfs"
    "$docker" rm -f "$caller" "$prep" >/dev/null 2>&1 || true
    if [[ -f "$state/image" ]]; then "$docker" image rm "$(cat "$state/image")" >/dev/null || true; fi
}

case "${1:-}" in
    prepare) prepare "$2" ;;
    freeze) freeze ;;
    pack-runtime) pack_runtime "$2" ;;
    run|outputs) run_step "$1" "$2" ;;
    stop) stop ;;
    *) exit 2 ;;
esac
