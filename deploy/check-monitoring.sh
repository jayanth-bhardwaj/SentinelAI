#!/usr/bin/env bash
# CI only. Use temporary credentials, no host secrets, no service ports.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export COMPOSE_DISABLE_ENV_FILE=1 SENTINEL_CONFIG=$work SENTINEL_MONITOR_DATA=$work
SENTINEL_IMAGE=sentinel:check SENTINEL_DOMAIN=monitor.example.org \
  docker compose --env-file /dev/null -f compose.production.yaml -f compose.journal.yaml --profile tools config --quiet
SENTINEL_IMAGE=sentinel:check SENTINEL_DOMAIN=localhost \
  docker compose --env-file /dev/null -f compose.production.yaml -f compose.private.yaml --profile tools config --format json > "$work/private.json"
python3 - "$work/private.json" <<'CHECK'
import json, sys
with open(sys.argv[1]) as config:
    stack = json.load(config)
ports = [(name, port.get("host_ip"), str(port["published"])) for name, service in stack["services"].items() for port in service.get("ports", [])]
assert ports == [("proxy", "127.0.0.1", "8443")], ports
assert stack["name"] == "sentinel-private"
CHECK
compose=(docker compose --env-file /dev/null -f compose.monitoring.yaml --profile collectors)
"${compose[@]}" config --quiet
image() { "${compose[@]}" config --images | grep "^$1:"; }
openssl req -newkey rsa:2048 -nodes -x509 -days 1 -subj /CN=localhost \
  -out "$work/server.crt" -keyout "$work/server.key" 2>/dev/null
cp "$work/server.crt" "$work/collector-ca.crt"
printf '%s\n' https://example.invalid/notifications > "$work/webhook"
openssl rand -hex 32 > "$work/token"
run=(docker run --rm --network none --user 0:0)
"${run[@]}" -v "$PWD/Caddyfile.private:/etc/caddy/Caddyfile:ro" \
  "$(image caddy)" caddy validate --config /etc/caddy/Caddyfile
"${run[@]}" -v "$work:/run/tls:ro" -v "$PWD/monitoring/collectors.Caddyfile:/etc/caddy/Caddyfile:ro" \
  "$(image caddy)" caddy validate --config /etc/caddy/Caddyfile
"${run[@]}" --entrypoint /bin/promtool -v "$work:/run/sentinel:ro" -v "$PWD/monitoring:/etc/prometheus:ro" \
  "$(image prom/prometheus)" check config /etc/prometheus/prometheus.yml
"${run[@]}" --entrypoint /bin/amtool -v "$work:/run/sentinel:ro" -v "$PWD/monitoring:/etc/alertmanager:ro" \
  "$(image prom/alertmanager)" check-config /etc/alertmanager/alertmanager.yml

# Exercise encrypted upload and readback against an isolated local repository.
export RESTIC_REPOSITORY_FILE=$work/repository RESTIC_PASSWORD_FILE=$work/password
export SENTINEL_OFFSITE_STATUS=$work/verified
printf '%s\n' "$work/repo" > "$work/repository"
openssl rand -hex 32 > "$work/password"
chmod 0600 "$work/repository" "$work/password"
cat > "$work/restic" <<'WRAPPER'
#!/usr/bin/env bash
exec docker run --rm -i --network none --user "$(id -u):$(id -g)" \
  -e RESTIC_REPOSITORY_FILE -e RESTIC_PASSWORD_FILE \
  -v "$(dirname "$RESTIC_PASSWORD_FILE"):$(dirname "$RESTIC_PASSWORD_FILE")" restic/restic:0.18.0 "$@"
WRAPPER
chmod 0700 "$work/restic"
export PATH="$work:$PATH"
restic --no-cache init
printf 'SELECT 1;\n' | gzip > "$work/data.sql.gz"
sha256sum < "$work/data.sql.gz" | cut -d' ' -f1 > "$work/data.sql.gz.sha256"
bash offsite.sh "$work/data.sql.gz"
test -s "$work/verified"
