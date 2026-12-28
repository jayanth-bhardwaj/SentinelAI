#!/usr/bin/env bash
# Install as a forced SSH command. Host configuration must be operator-controlled.
set -euo pipefail
set -a
source /etc/sentinelai/release.conf
set +a
image=${SSH_ORIGINAL_COMMAND:-}
registry=${SENTINEL_REPOSITORY:?set the allowed registry repository}
[[ $image == "$registry@"* && ${image#*@} =~ ^sha256:[a-f0-9]{64}$ ]] || exit 2
exec bash /opt/sentinelai/deploy/release.sh deploy "$image"
