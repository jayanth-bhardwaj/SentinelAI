#!/usr/bin/env bash
# Encrypt one verified snapshot using the operator's existing restic repository.
set -euo pipefail
umask 077
archive=${1:?supply the verified .sql.gz archive}
marker=${SENTINEL_OFFSITE_STATUS:?set a separate absolute offsite marker path}
[[ $archive == /* && $marker == /* && $marker != "${SENTINEL_BACKUP_STATUS:-}" && $marker != "$archive"* ]] || exit 2
for path in "${RESTIC_REPOSITORY_FILE:?}" "${RESTIC_PASSWORD_FILE:?}"; do
  [[ $path == /* && -f $path && ! -L $path && $(stat -c %a "$path") =~ ^[46]00$ ]] || exit 2
done
unset RESTIC_REPOSITORY RESTIC_PASSWORD RESTIC_PASSWORD_COMMAND
bash "$(dirname "$0")/mysql-backup.sh" verify "$archive"
id=$(restic --no-cache backup --json --tag sentinelai --stdin --stdin-filename data.sql.gz < "$archive" |
  python3 -c 'import json, sys
for line in sys.stdin:
    item = json.loads(line)
    if item.get("message_type") == "summary":
        print(item["snapshot_id"])')
[[ $id =~ ^[a-f0-9]{8,64}$ ]] || exit 1
# Verify this exact remote snapshot even if another backup completes in parallel.
actual=$(restic --no-cache dump "$id" /data.sql.gz | sha256sum)
[[ ${actual%% *} == "$(cat "$archive.sha256")" ]] || { echo 'Remote checksum mismatch.' >&2; exit 1; }
tmp=$(mktemp "${marker}.XXXXXXXX")
stat -c %Y "$archive" > "$tmp"
chmod 0644 "$tmp"
mv -fT -- "$tmp" "$marker"
echo "Verified remote snapshot $id"
