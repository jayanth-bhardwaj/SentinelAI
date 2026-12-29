# Production releases

Use this guide for a single Linux deployment host. For a local installation use the [development steps](../README.md#run-on-a-development-machine). The existing [systemd services](deployment.md) remain available. Never start two installations on one writable database.

## What runs where

[Compose](../deploy/compose.production.yaml) starts Caddy, the API and one worker. [Caddy](../deploy/Caddyfile) accepts public HTTP and HTTPS, obtains certificates, redirects to HTTPS and forwards the console, API and telemetry to port 8100 on a private network. The application trusts forwarded addresses only from Caddy at `172.28.139.2`. Reserve `172.28.139.0/24` or change the subnet, proxy address and trusted address together. Only ports 80 and 443 are published. Caddy stores certificates in the persistent `tls` volume.

The [application image](../Dockerfile) contains the console, collectors, Python services and migrations. It runs as UID 10001 with read-only application files. It does not bundle database contents or optional language model weights. The database is a separate MySQL 8.4 service. The one-shot migration container alone receives schema-change credentials. See [database checks](../backend/release.py).

## Prepare a host

1. Install Docker Engine with Compose v2 supporting `up --wait`, Bash, flock, curl, gzip, GNU coreutils and MySQL 8 client utilities. Use a local Docker daemon. Allow access to the approved registry. Point one public DNS name at the host and allow inbound TCP 80 and 443. Restrict access during setup. Keep MySQL private. Allow only necessary outbound traffic for probes, integrations and certificates.
2. Place a reviewed copy of the repository at `/opt/sentinelai`. Store the following **non-secret settings** in an operator-controlled shell file at `/etc/sentinelai/release.conf`. Substitute your domain and registry. Make the release state directory private to the deployment account, mode 0700, on encrypted storage separate from the database. The example uses rootful Docker without user namespace remapping.

```sh
SENTINEL_DOMAIN=monitor.example.org
SENTINEL_CONFIG=/etc/sentinelai
SENTINEL_STATE=/var/lib/sentinel-releases
SENTINEL_MYSQL_CONFIG=/etc/sentinelai/backup.cnf
SENTINEL_REPOSITORY=ghcr.io/owner/sentinelai
SENTINEL_REGISTRATION=closed
```

3. Make an empty dedicated database using UTF-8 (`utf8mb4`) or prepare an existing SentinelAI database with Alembic migration history. Give the runtime account SELECT, INSERT, UPDATE and DELETE on this database. Give a separate migration account the additional schema privileges needed by the migrations. Use a separate read-only dump account with the privileges needed for [backup](recovery.md). Require verified TLS for all three. Use a stable database endpoint that reaches the same server throughout the release.
4. Prepare `runtime/` and `migration/` under `SENTINEL_CONFIG`. In **each** directory provide the database CA certificate as `ca.pem` and a different `database.url`. Make the directories readable and searchable by container UID 10001. Set URL files to 0400, owned by that mapped UID. Avoid symlinks. Write one SQLAlchemy URL per file using the following pattern with a URL-encoded username and password. The CA path is inside the container.

```text
mysql+pymysql://USER:PASSWORD@DB_HOST:3306/DATABASE?charset=utf8mb4&ssl_ca=/run/sentinel/ca.pem&ssl_check_hostname=true
```

5. Supply the backup client's `[client]` settings in `backup.cnf`, mode 0400 or 0600, readable by the deployment account. Include host, port, user, password, a host-side `ssl-ca` path and `ssl-mode=VERIFY_IDENTITY`. Never put credentials in source control, command arguments or workflow logs. For rotation replace files securely, redeploy the same digest and confirm worker and API health.
6. Before switching from another installation, plan downtime, pause collectors or buffer input, stop all previous writers and take a verified independent snapshot. Check database capacity and test the restore procedure. [Disk checks](../deploy/check-space.sh) require at least 4096 MiB free on the Docker and release state filesystems. Increase `SENTINEL_MIN_FREE_MIB` to allow for your dump and build size. If Docker's internal path is inaccessible, set `SENTINEL_DOCKER_STORAGE` to its actual accessible mount point. This check cannot measure remote MySQL capacity. No pruning runs automatically.

## Build and publish

The [version file](../VERSION) supplies the API version. Update it, both frontend package versions and the [release notes](../CHANGELOG.md) together. Build from a clean reviewed commit. Use the full commit ID as the image tag. Deploy by digest, the registry's immutable content identifier.

```sh
cd /opt/sentinelai
set -a
source /etc/sentinelai/release.conf
set +a
tag="$SENTINEL_REPOSITORY:$(git rev-parse HEAD)"
bash deploy/build.sh "$tag"
docker push "$tag"
docker image inspect "$tag" --format '{{index .RepoDigests 0}}'
```

[Build checks](../deploy/build.sh) validate the Compose and proxy configurations, compile TypeScript, package the Python dependencies and run a read-only container check with disposable SQLite storage. Use registry accounts with separate publish and pull permissions. For repeatable operations retain the previous image and its matching deployment files.

## Deploy and create the first user

Load the host settings above. Run the [release script](../deploy/release.sh) with the verified registry reference. Keep a maintenance window for each release. This procedure stops and recreates services.

```sh
export SENTINEL_IMAGE="$SENTINEL_REPOSITORY@sha256:REPLACE_WITH_64_HEX_DIGITS"
bash deploy/release.sh check "$SENTINEL_IMAGE"
bash deploy/release.sh deploy "$SENTINEL_IMAGE"
stack=(docker compose --env-file /dev/null -p sentinel-production -f deploy/compose.production.yaml)
"${stack[@]}" ps
"${stack[@]}" exec api python -m backend.role operator Administrator --create
curl --fail "https://$SENTINEL_DOMAIN/api/version"
curl --fail "https://$SENTINEL_DOMAIN/api/ready"
```

The [account utility](../backend/role.py) prompts twice for a password. It rejects existing usernames in create mode. Use the same command with role `Member` for new staff. Omitting `--create` changes an existing user's role. No default administrator or password is shipped. Sign in over HTTPS and verify a controlled project before reopening traffic.

The release script compares server UUID, database name and installed revision across credentials. An empty database can be initialized. Unknown or conflicting revisions and populated databases without migration history stop the release. Before a schema change on an existing database it verifies the backup destination, stops this stack, dumps the database, verifies the archive and checks disk space again. The migration holds a MySQL lock, checks the expected state again, upgrades and compares the tables with the application models. A successful release requires healthy containers and an HTTPS readiness response through Caddy. The script records the active and previous successful digests in `$SENTINEL_STATE/releases`.

## Diagnose a private installation

From the repository root, run `python -m backend.doctor` with the same interpreter and settings as the service. On Compose use `"${stack[@]}" exec api python -m backend.doctor`. It reads local files and queries the configured database. It does not change the schema, trigger tasks or output credentials. A zero exit status means the checks passed. Run the HTTP health and readiness checks as well. The command cannot prove that a proxy routes requests correctly or that external senders can connect.

| Failing check | What to do |
| --- | --- |
| Configuration or database | Check the service's private file permissions, driver, database endpoint, TLS and grants. Never print connection strings to a shared terminal. |
| Schema | Verify the database identity, make and restore-test a backup, then follow the [upgrade guide](operations.md#upgrade-and-deployment). Do not stamp a revision to bypass a mismatch. |
| Console | Rebuild from the same checkout with `npm --prefix frontend ci` followed by `npm --prefix frontend run build`. For containers replace the whole image. The check compares release metadata, bundle references and the downloadable Python collectors. |
| Python dependency | Reinstall the pinned backend requirements in the service environment. Restart the affected service and verify an actual export. |
| Worker or deadlines | Inspect backlog, clock skew and worker build. Check the worker heartbeat in production. An idle embedded development worker has no heartbeat. |

Before a future production release, `bash deploy/release.sh check "$SENTINEL_IMAGE"` runs preflight only. It can download images, create the private state directory and lock, and run temporary containers. It checks Docker capacity, proxy configuration and database identities, including the backup client when an existing schema needs upgrading. It does not stop services, perform a dump, run a migration, obtain certificates or record a successful deployment. Test the restore separately.

## Monitoring and integrations

- [Health](../backend/main.py) at `/api/health` checks API and database connectivity. Production `/api/ready` also checks the migration revision, scheduled work and [worker heartbeat](../backend/runtime.py). A worker updates the heartbeat every 15 seconds. A missing heartbeat, a different build or an age over 60 seconds fails readiness even on an idle system. Keep clocks synchronized. A backlog can fail readiness while ingestion still works.
- Compose restarts exited processes. Docker health status alone does not restart a hung process. Alert on sustained failures and check `"${stack[@]}" logs --tail=100 worker api` before restarting a stuck worker with `"${stack[@]}" restart worker`. Run `"${stack[@]}" exec worker python -m backend.worker --check` to confirm recovery.
- For [delivery](operations.md#external-delivery), place private files in the runtime directory. Set `SENTINEL_DESTINATIONS_FILE` and `SENTINEL_SMTP_PASSWORD_FILE` to their container paths under `/run/sentinel/`. Supply `SENTINEL_SMTP_HOST`, `SENTINEL_SMTP_FROM`, `SENTINEL_SMTP_USER` and optionally `SENTINEL_SMTP_PORT`. Confirm destination mappings before restarting an existing queue.
- Schedule regular [backups and restore drills](recovery.md) independently of deployments. For backup visibility, publish the marker from the host to a writable location under the runtime directory using `SENTINEL_BACKUP_STATUS`. Set `SENTINEL_CONTAINER_BACKUP_STATUS` to the same marker's container path. Keep archives outside that directory.

## Rollback and interrupted upgrades

Run `bash deploy/release.sh rollback` with the same host settings. It allows the previous healthy image only on the same server, database and schema. This rolls back application code. It retains the host configuration, Caddy configuration and existing database contents. Check compatibility of the deployment files and restore the matching reviewed versions if needed. Refresh `SENTINEL_IMAGE` in the operator shell after switching.

If a backup fails before migration begins, the script checks that the previous image still expects the installed schema on the same database. When this check succeeds or a same-schema release fails after shutdown, the script attempts to restore the last healthy image and still exits with an error. If a schema change has begun, recovery state is unclear or a first install fails, it holds services for manual recovery. MySQL can commit table changes even during a failed migration. Preserve the release state, failed database, backup and logs. Never stamp a revision manually to bypass a failed check. Inspect the migration state before retrying. For recovery, restore into a separate database, use the matching release and a new state directory, verify restored data and sessions in isolation and switch traffic only after the [recovery checks](recovery.md) pass. Reconcile writes since the backup.

## GitHub Actions

The release workflow runs tests with disposable MySQL and builds the image on pull requests and pushes to main. Manual runs on main also publish to GitHub Container Registry. Deployment requires choosing the deploy input. Configure a protected `production` environment restricted to main with required reviewers. Set its variable `DEPLOY_HOST` to the deployment hostname. Provide `DEPLOY_KNOWN_HOSTS` from an independently verified SSH host key and `DEPLOY_KEY` as a dedicated private key. Use a pull-only registry login on the host.

Install the reviewed [receiver](../deploy/receive-release.sh) and release scripts at the host paths above. Restrict the corresponding SSH public key in the `sentinel-deploy` account's authorized keys with `restrict,command="bash /opt/sentinelai/deploy/receive-release.sh"`. The receiver accepts only digests for the configured repository. Protect the host checkout and configuration against unauthorized edits. Docker access is privileged. Review changes to host scripts separately before enabling each release. Workflow runs do not update those files or provision infrastructure.
