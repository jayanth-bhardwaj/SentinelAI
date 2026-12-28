# Running scheduled checks and training

The private preview can sleep and requires browser authentication. For continuous operation, use an always-on host with MySQL 8, a stable HTTPS endpoint and a service supervisor. Allow only authorized users on this installation. Keep registration behind access controls. The examples here assume a Linux host with systemd and a TLS reverse proxy on the same machine.

For the separate Docker installation with automatic HTTPS, private registration and a worker heartbeat, follow [Production releases](production.md). Keep only one deployment writing to a database at a time.

## Process layout

By default the API starts three website check loops and one model training loop. The same process removes expired sign-ins every five minutes in batches of up to 500, with a one-second pause between full batches. For separate services, set `SENTINEL_WORKERS=external` on the API and start `python -m backend.worker` on the same application version and database. Run one worker process per installation. If the API restarts, the worker can continue writing observations and updating models. Due times live in MySQL. Resuming after downtime checks current conditions without inventing missing data.

## Installation

1. Prepare a dedicated unprivileged `sentinelai` account and group. Install the [Python environment and frontend build](../README.md#run-on-a-development-machine) under `/opt/sentinelai` with read and execute access for this user. Keep code and the virtual environment operator-owned. Deploy only the required components. Run migrations before starting any new application version. [Take and verify a backup](recovery.md) first.
2. Configure a root-owned mode 0600 file at `/etc/sentinelai.env`. Set `DATABASE_URL` for the application database using the SQLAlchemy mysql+pymysql driver, `COOKIE_SECURE=true`, `SENTINEL_DEMO=false` and `SENTINEL_WORKERS=external`. Use encrypted connections to remote databases. Run `python -m alembic upgrade head` with separate migration credentials pointing to the same database, then check `python -m alembic current`. Keep monitoring source credentials on their respective collectors.
3. Configure the HTTPS reverse proxy to forward only the intended host to 127.0.0.1 port 8100. Protect registration, enforce request limits and keep tokens and request bodies out of logs. Limit network access to the application database and control outbound access for website probes. Use a dedicated ingest path for authorized project keys.
4. Review the two [example units](../deploy/systemd). From the repository root, install them on the deployment host.

```sh
sudo install -m 0644 deploy/systemd/sentinel-{api,worker}.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sentinel-api.service sentinel-worker.service
sudo systemctl status sentinel-api.service sentinel-worker.service
curl --fail http://127.0.0.1:8100/api/health
curl --fail http://127.0.0.1:8100/api/ready
```

## Health and recovery

Use `/api/health` for basic API and database connectivity. Alert on sustained HTTP 503 responses from `/api/ready`. It also checks for website checks overdue by more than three minutes and enabled training jobs overdue by more than five minutes. Reporting deadlines, outstanding escalation steps and queued notification deliveries more than three minutes overdue also fail readiness. Each worker loop restarts independently after an unexpected failure. With the default systemd settings an idle queue cannot reveal a stopped worker. In production mode a worker heartbeat expires after 60 seconds. Monitor the process separately. Keep ingest available during a worker backlog to avoid losing measurements.

MySQL pool checkout and PyMySQL connection setup each have a four-second timeout. These limits do not cap query execution. Database connection failures and pool exhaustion return HTTP 503 with a five-second retry hint. Retry ingestion with the original event IDs. For other writes, verify the saved state before repeating the action.

## Verify operation

- Confirm sign-in over HTTPS. Add an authorized test website and verify the time of the next two readings while its dashboard is closed. Check the worker log with `journalctl -u sentinel-worker.service`. The API health endpoint alone cannot establish worker health.
- Import 40 or more dated numeric samples in a test project. Allow about 60–90 seconds on an idle server. Verify the saved version under **ML Analytics**. Restart the API and verify the same version remains available.
- Run any [source collectors](monitoring.md) under their own supervisors. Use one resource per project, short-lived provider credentials where available and a protected ingest key. Confirm a live event arrives and that duplicates are skipped. The provider connector retries transient delivery failures in watch mode. For restart recovery configure the [private queue or multi-report buffer](operations.md#buffering-and-replay). Investigate persistent gaps and permanent delivery errors.
- Monitor service restarts, database space, stale observations and overdue jobs independently. `SELECT COUNT(*) FROM projects WHERE next_check < UNIX_TIMESTAMP() - 180 OR (auto_train = 1 AND training_due < UNIX_TIMESTAMP() - 300)` counts projects with delayed work. Investigate sustained delays. Set up backup restores, external paging and access reviews before relying on the installation for operations.

To return to embedded scheduling, stop and disable the worker service, remove the external setting and restart the API. Downgrading the model migration deletes model history. Keep the database backup available for rollback.

## Reporting and administration upgrade

Use the [upgrade steps](operations.md#upgrade-and-deployment) on a verified backup first. Install the updated Python requirements in the API and worker environments before enabling reports. Check that the application and database volumes have enough space for the dependencies and indexes. Check the new revision with `python -m alembic current`. The reporting and governance upgrade ends at `cc71da6e3a09`. The current release also adds the worker heartbeat in `d4a8b236f015`. Restart both processes together with matching settings. The worker supervises report delivery and age expiry alongside existing jobs. Overdue report and retention deadlines also affect readiness after three minutes.

For private settings on Linux, optionally configure `DATABASE_URL_FILE`, `MYSQL_PASSWORD_FILE`, `SENTINEL_SMTP_PASSWORD_FILE` or `SENTINEL_DESTINATIONS_FILE`. Use an absolute path to a regular UTF-8 file of at most 64 KiB, owned by the service account or root and readable only by its owner. Use a protected parent directory and mode 0400 or 0600. Do not use symlinks. The file overrides the matching environment value. Store the same JSON structure described in the [delivery guide](operations.md#external-delivery) for destinations. Database settings load at startup. Restart both processes after rotation and check queued jobs. A missing or invalid configured file does not fall back to a plaintext environment value.

Verify an owner and an accepted viewer can open Reports. Check the scheduled email destination before enabling it. Check the owner can still collect a sample and the viewer has no write access unless the owner assigned an incident role. Check `/api/ready`, worker logs and the backup marker. Keep external delivery disabled during recovery drills.
