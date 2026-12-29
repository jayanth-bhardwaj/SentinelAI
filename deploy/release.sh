#!/usr/bin/env bash
# Run from a trusted checkout on a single Linux deployment host.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
fail() { echo "$*" >&2; exit 1; }
mode=${1:-}
state=${SENTINEL_STATE:?set a private release state directory}
domain=${SENTINEL_DOMAIN:?set the public hostname}
[[ $state == /* && $state != / && ${SENTINEL_CONFIG:-} == /* ]] || fail "Use absolute paths."
[[ $domain =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$ ]] || fail "Invalid public hostname."
[[ $mode == deploy || $mode == check || $mode == rollback ]] || fail "Use check IMAGE, deploy IMAGE or rollback."
mkdir -p -- "$state"
[[ ! -L $state && -O $state && $(stat -c %a "$state") == 700 ]] || fail "Use your own 0700 state directory."
exec 9>"$state/lock"
flock -n 9 || fail "Another release is running."
active= previous=
if [[ -f $state/releases ]]; then
  active=$(sed -n '1p' "$state/releases")
  previous=$(sed -n '2p' "$state/releases")
fi
image=${2:-}
if [[ $mode == rollback ]]; then
  [[ -n $previous ]] || fail "No previous healthy release."
  image=${previous##* }
fi
pinned() { [[ $1 =~ ^[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}$ ]]; }
pinned "$image" || fail "Use an immutable registry image digest."
export SENTINEL_OFFSITE_ENABLED=0
export SENTINEL_IMAGE=$image COMPOSE_DISABLE_ENV_FILE=1 SENTINEL_COMPOSE=0 SENTINEL_BACKUP_TLS=1
files=(-f compose.production.yaml)
if [[ ${SENTINEL_JOURNAL:-0} == 1 ]]; then
  files+=(-f compose.journal.yaml)
fi
compose() {
  docker compose --env-file /dev/null --project-name sentinel-production \
    "${files[@]}" "$@"
}
compose --profile tools config --quiet
bash check-space.sh "$state"
compose pull api proxy
bash check-space.sh "$state"
proxy=$(compose config --images | grep '^caddy:')
docker run --rm --network none -e SENTINEL_DOMAIN -v "$PWD/Caddyfile:/etc/caddy/Caddyfile:ro" \
  "$proxy" caddy validate --config /etc/caddy/Caddyfile

plan() { compose run --rm --no-deps -T "$1" python -m backend.release plan; }
expected=$(plan migrate)
[[ $expected =~ ^[a-fA-F0-9-]{36}\ [a-zA-Z][a-zA-Z0-9_]{0,60}\ (empty|[a-f0-9]{12})\ [a-f0-9]{12}$ ]] || fail "Unexpected database preflight."
runtime_plan=$(plan api)
[[ $runtime_plan == "$expected" ]] || fail "Runtime and migration database mismatch."
read -r server database current target <<< "$expected"
identity="$server $database"
if [[ -n $active && $active != "$identity $current "* ]]; then
  fail "Last healthy deployment and database disagree. Review recovery instructions."
fi
if [[ $mode == rollback && ( $current != "$target" || $previous != "$identity $current "* ) ]]; then
  fail "Rollback would cross a schema change. Restore separately."
fi

backup=0
if [[ $current != empty && $current != "$target" ]]; then
  conf=${SENTINEL_MYSQL_CONFIG:?supply a private MySQL client file}
  [[ $conf == /* && -f $conf && ! -L $conf && $(stat -c %a "$conf") =~ ^[46]00$ ]] || fail "Check backup client file permissions."
  command -v mysqldump >/dev/null || fail "Install MySQL 8 client utilities."
  actual=$(mysql --defaults-file="$conf" --ssl-mode=VERIFY_IDENTITY -N -B "$database" \
    -e "SELECT CONCAT(@@server_uuid,' ',DATABASE(),' ',version_num) FROM alembic_version")
  [[ $actual == "$identity $current" ]] || fail "Backup database mismatch."
  backup=1
fi

if [[ $mode == check ]]; then
  echo "Preflight passed for $image. Schema $current -> $target. No services stopped."
  exit 0
fi

start() {
  compose up -d --force-recreate --wait --wait-timeout 150 worker api proxy &&
    curl --silent --show-error --fail --noproxy '*' --resolve "$domain:443:127.0.0.1" \
      --max-time 10 --retry 8 --retry-all-errors --retry-delay 5 "https://$domain/api/ready" |
      grep -Fq '"status":"ready"'
}

recover() {
  local rc=$?
  trap - EXIT
  echo "Release interrupted. Check the services and database." >&2
  # Before DDL, a failed snapshot can safely return to the old schema.
  # After DDL begins, never infer that a stale version row means no changes.
  if [[ -n $active && ( $migrating == 0 || $current == "$target" ) ]]; then
    export SENTINEL_IMAGE=${active##* }
    if pinned "$SENTINEL_IMAGE" && runtime_plan=$(plan api) &&
      [[ $runtime_plan == "$identity $current $current" ]] && start; then
      echo "Previous application restored. Deployment failed." >&2
      exit "$rc"
    fi
  fi
  compose stop proxy api worker || true
  echo "Services held for manual recovery. No database downgrade attempted." >&2
  exit "$rc"
}

migrating=0
trap recover EXIT
compose stop proxy api worker
if (( backup )); then
  archive=$(bash mysql-backup.sh backup "$state/backups" "$database")
  bash mysql-backup.sh verify "$archive"
  echo "Verified pre-upgrade backup $archive"
  bash check-space.sh "$state"
fi
migrating=1
compose run --rm --no-deps -T migrate python -m backend.release apply --expected "$expected"
start
new="$identity $target $image"
if [[ $new != "$active" ]]; then
  printf '%s\n%s\n' "$new" "$active" > "$state/releases.next"
  mv -fT "$state/releases.next" "$state/releases"
fi
trap - EXIT
echo "Healthy release $image on schema $target"
