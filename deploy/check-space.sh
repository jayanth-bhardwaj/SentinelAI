#!/usr/bin/env bash
# Run on the local Docker host. Never prune operator data to make space.
set -euo pipefail
minimum=${SENTINEL_MIN_FREE_MIB:-4096}
[[ $minimum =~ ^[1-9][0-9]{0,6}$ ]] || exit 2
root=${SENTINEL_DOCKER_STORAGE:-$(docker info --format '{{.DockerRootDir}}')}
[[ $root == /* ]] || { echo "Cannot locate local Docker storage." >&2; exit 2; }
for device in "$root" "$@"; do
  available=$(df -Pk -- "$device" | awk 'END { print $4 }') || {
    echo "Cannot inspect $device. Set SENTINEL_DOCKER_STORAGE to its accessible mount point." >&2
    exit 2
  }
  if [[ ! $available =~ ^[0-9]+$ ]] || (( available < minimum * 1024 )); then
    echo "Insufficient free space on $device. Require at least $minimum MiB." >&2
    exit 1
  fi
done
