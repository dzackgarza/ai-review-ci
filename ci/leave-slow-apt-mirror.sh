#!/usr/bin/env bash
# leave-slow-apt-mirror.sh LIST
#
# LIST is an apt mirror list, one "URI<tab>priority:N" per line, first choice
# first (apt-transport-mirror(1)). Drop the first mirror when it does not send
# an index of the running release at 2 MB/s, as long as another one is left.
set -euo pipefail

list="$1"
mirror="$(head --lines 1 "$list" | cut --fields 1)"
codename="$(. /etc/os-release && printf '%s' "$VERSION_CODENAME")"
index="${mirror%/}/dists/$codename/universe/binary-amd64/Packages.xz"

if speed="$(curl --fail --silent --show-error --location --output /dev/null \
	--connect-timeout 5 --max-time 8 --write-out '%{speed_download}' "$index")" &&
	((${speed%.*} >= 2000000)); then
	echo "$mirror sends ${speed%.*} bytes/s"
	exit 0
fi
if (($(grep --count . "$list") < 2)); then
	echo "$mirror is slow (${speed%.*} bytes/s), and $list has no other mirror"
	exit 0
fi
sudo sed --in-place 1d "$list"
echo "::notice::left the package mirror $mirror (${speed%.*} bytes/s); apt now uses $(head --lines 1 "$list" | cut --fields 1)"
