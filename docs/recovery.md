# Backup and recovery

Run snapshots from a trusted Linux host with Bash, GNU coreutils, gzip and MySQL 8 clients. Use a private, encrypted backup volume separate from MySQL and the application disk. Each snapshot includes password hashes, session digests, monitoring data and access grants. Keep archives and checksums out of the web root, repositories and logs. Checksums detect accidental changes. Trust only known backup sources.

## Take and verify a snapshot

Use a dedicated MySQL client settings file with a `[client]` section. Supply host, user, password and verified TLS settings for a remote connection. Restrict the file to its owner with mode 0600 or 0400. Give the backup account read access to the application schema. Avoid concurrent migrations and schema changes during a snapshot.

```sh
export SENTINEL_MYSQL_CONFIG=/etc/sentinel-backup.cnf
archive=$(bash deploy/mysql-backup.sh backup /var/backups/sentinelai sentinel)
bash deploy/mysql-backup.sh verify "$archive"
```

The destination must be owned by the backup user with mode 0700. The command creates a compressed transactional snapshot, checks it and publishes the archive and checksum together in a new directory. It exits with a failure if the dump or validation fails. For a one-time snapshot of the repository's Docker Compose database use `SENTINEL_COMPOSE=1 bash deploy/mysql-backup.sh backup /path/to/private/directory sentinel` from the repository root. Keep Docker privileges off the scheduled backup account.

## Daily schedule

The optional systemd examples use the service account `sentinel-backup`, application directory `/opt/sentinelai` and paths above. Create the account, provision a protected client file and create the backup directory on the mounted backup volume first. Test a manual snapshot under that account before enabling the timer.

```sh
sudo install -m 0644 deploy/systemd/sentinel-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sentinel-backup.timer
sudo systemctl list-timers sentinel-backup.timer
```

The timer runs daily around 02:00 UTC and catches up on a missed run. Alert on failed jobs, no new snapshot in 26 hours and low space. Use independent retention and encrypted off-site replication. The script never prunes backups. A daily schedule can lose up to a day of writes even when every backup succeeds. Configure and test binary log recovery for a shorter recovery window.

## Restore drill

Use an isolated recovery server with a separate settings file and permissions to create a new schema. Never use a production destination. Keep external workers stopped, network egress restricted and restored data private. The restore command checks integrity and refuses existing schema names. It only accepts names starting with `sentinel_restore_`.

```sh
export SENTINEL_MYSQL_CONFIG=/etc/sentinel-restore-test.cnf
bash deploy/mysql-backup.sh restore-test "$archive" sentinel_restore_drill_01
```

Compare the migration version, row counts, project ownership, access grants, readings, model history and incident evidence with the snapshot source. A failed import can leave a partial test database. Use a fresh name for another drill. Retire drill databases using your secure data disposal process.

During an actual recovery, isolate writes, preserve the failed state, restore to a new database and validate the matching application version. Invalidate restored sessions and rotate affected keys before opening traffic. Reconcile account suspensions and revoked shares since the snapshot. Verify sign-in, ingestion, worker progress, health and readiness before switching traffic. Record data loss and elapsed recovery time.

## Release rollback

The access migration adds a column and an invitation table. Reverting to older code removes enforcement of suspended accounts. Keep traffic restricted and revoke affected access before reverting. Downgrading the schema drops all invitations and suspension flags. Prefer retaining the additive schema and deploying a corrected release. Verify the rollback procedure on a disposable copy before production.
