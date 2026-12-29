#!/usr/bin/env bash
# Requires MySQL 8 clients. Supply credentials via a protected client file.
set -euo pipefail
umask 077
operation=${1:?use backup, verify or restore-test}
path=${2:?provide a backup directory or archive}
database=${3:-sentinel}
[[ $database =~ ^[a-zA-Z][a-zA-Z0-9_]{0,60}$ ]] || exit 2

client() {
  local program=$1
  shift
  if [[ ${SENTINEL_COMPOSE:-0} == 1 ]]; then
    docker compose exec -T mysql sh -ec 'export MYSQL_PWD="$MYSQL_PASSWORD"; program=$1; shift; exec "$program" --user="$MYSQL_USER" "$@"' sh "$program" "$@"
  else
    local config=${SENTINEL_MYSQL_CONFIG:?supply a protected MySQL client file}
    [[ -f $config && $(stat -c %a "$config") =~ ^[46]00$ ]] || { echo 'Use a 0400 or 0600 client file.' >&2; exit 2; }
    local -a tls=()
    if [[ ${SENTINEL_BACKUP_TLS:-0} == 1 ]]; then
      tls=(--ssl-mode=VERIFY_IDENTITY)
    fi
    "$program" --defaults-file="$config" "${tls[@]}" "$@"
  fi
}

verify() {
  local hash
  hash=$(sha256sum < "$1")
  [[ ${hash%% *} == "$(cat "$1.sha256")" ]] || { echo 'Checksum mismatch' >&2; exit 1; }
  gzip -t -- "$1"
}

case "$operation" in
  backup)
    mkdir -p -- "$path"
    [[ ! -L $path && -O $path && $(stat -c %a "$path") == 700 ]] || { echo 'Use your own private 0700 directory.' >&2; exit 2; }
    work=$(mktemp -d "$path/.pending.XXXXXXXX")
    trap 'rm -f -- "$work/data.sql.gz" "$work/data.sql.gz.sha256"; rmdir -- "$work"' EXIT
    file="$work/data.sql.gz"
    client mysqldump --single-transaction --quick --skip-lock-tables --no-tablespaces --set-gtid-purged=OFF --skip-add-drop-table --hex-blob "$database" | gzip -c > "$file"
    sha256sum < "$file" | cut -d' ' -f1 > "$file.sha256"
    verify "$file"
    dest="$path/$database-$(date -u +%Y%m%dT%H%M%SZ)-${work##*.}"
    mv -T -- "$work" "$dest"
    trap - EXIT
    # Publish only a completion timestamp, after verification and atomic promotion.
    if [[ -n ${SENTINEL_BACKUP_STATUS:-} ]]; then
      [[ $SENTINEL_BACKUP_STATUS == /* ]] || { echo 'Use an absolute backup status path.' >&2; exit 2; }
      marker=$(mktemp "${SENTINEL_BACKUP_STATUS}.XXXXXXXX")
      date -u +%s > "$marker"
      chmod 0644 "$marker"
      mv -fT -- "$marker" "$SENTINEL_BACKUP_STATUS"
    fi
    if [[ ${SENTINEL_OFFSITE_ENABLED:-0} == 1 ]]; then
      bash "$(dirname "$0")/offsite.sh" "$dest/data.sql.gz" >&2
    fi
    echo "$dest/data.sql.gz"
    ;;
  verify) verify "$path" ;;
  restore-test)
    # Only create a new, explicitly named recovery database. Never reuse an existing schema.
    [[ $database == sentinel_restore_* && ${SENTINEL_COMPOSE:-0} != 1 ]] || exit 2
    verify "$path"
    client mysql -e "CREATE DATABASE \`$database\`"
    gzip -dc -- "$path" | client mysql --binary-mode "$database"
    client mysql "$database" -e 'SELECT version_num FROM alembic_version; SELECT COUNT(*) AS projects FROM projects; SELECT COUNT(*) AS readings FROM observations; SELECT COUNT(*) AS users FROM users;'
    ;;
  *) exit 2 ;;
esac
