#!/usr/bin/env bash
# Build and smoke-test the exact image that will be published.
set -euo pipefail
cd "$(dirname "$0")/.."
image=${1:?supply a local image tag}
revision=${2:-$(git rev-parse HEAD)}
bash deploy/check-space.sh
export SENTINEL_IMAGE=$image SENTINEL_CONFIG=/etc/sentinelai SENTINEL_DOMAIN=monitor.example.org
export COMPOSE_DISABLE_ENV_FILE=1
compose=(docker compose --env-file /dev/null -f deploy/compose.production.yaml --profile tools)
"${compose[@]}" config --quiet
proxy=$("${compose[@]}" config --images | grep '^caddy:')
docker run --rm --network none -e SENTINEL_DOMAIN -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" \
  "$proxy" caddy validate --config /etc/caddy/Caddyfile
docker build --pull --build-arg "REVISION=$revision" --tag "$image" .
docker run --rm --read-only --network none --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
  -e SENTINEL_ENV=test -e DATABASE_URL=sqlite:////tmp/test.db "$image" sh -ec '
  test "$(id -u)" = 10001
  test -s frontend/dist/index.html
  python -m alembic upgrade head
  python -m alembic check
  python -c "from backend.main import app; assert app.version"
  python -c "from backend.runtime import pulse; pulse()"
  python -m backend.worker --check
  python -m backend.doctor
'
