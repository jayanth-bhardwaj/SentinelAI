# Batch 14 • Monitor SentinelAI privately

[Real Project 1](real-project-1.md) is the proposed test store. [Download its design as a PDF](Real-Project-1.pdf). The components here monitor SentinelAI itself. Installing the software does not provision a server, a private network, a webhook or a backup destination.

## Deployment boundaries

Use an always-on, private Linux host for continuous operation. The development preview may sleep. The application image includes the compiled console and needs no Node installation at runtime. Build from the tracked package lock with `npm --prefix frontend ci` on a persistent builder or use GitHub Actions. A scratch copy of node_modules can disappear after restart. Reinstall dependencies from the lock if needed. Keep a separate durable volume for the database, local backups and monitoring data. Reserve room for database growth, indexes and restore drills. The 4096 MiB release check is a minimum free-space guard.

Follow the [production guide](production.md) for host preparation. The base production proxy publishes ports 80 and 443. Restrict ingress to the private network for a private deployment. Do not start that public-facing configuration on a public address just to test a collector. The optional monitoring stack uses the existing sentinel-production_edge Docker network and exposes no monitoring UI ports.

## Administrator dashboard

Install the updated backend requirements and rebuild the console together. Restart the API and worker after the update. No schema migration is added by Batch 14. Open **Security Center → Platform health** as a SentinelAI administrator. It refreshes every 30 seconds while visible. Use Refresh health for a new sample.

| Signal | Interpretation |
| --- | --- |
| API CPU and memory | Process CPU between samples, where one busy core is 100 percent. The first reading needs another sample. Memory is resident RAM for this API process. |
| Free disk | Free space on the application filesystem. Monitor the MySQL, backup and Docker volumes separately. |
| Database probe and API connections | Time for a simple query and checked-out MySQL connections versus the API pool limit, including overflow. The health query itself uses a connection. |
| Worker | Embedded measures the scheduler loop in the API. Production checks the separate worker's release and last heartbeat. Unverified means an external development worker has no shared heartbeat. |
| Queues | Due count and oldest wait by queue. Disabled training and acknowledged or resolved escalations are excluded. A current heartbeat cannot guarantee every job succeeded. |
| Backups | Local and optional remote markers use a 26-hour freshness window. A verified archive is only one step in a database restore drill. |

## Private metrics and notifications

1. In a trusted secret store generate a random credential of at least 32 characters. Provision it as `$SENTINEL_CONFIG/runtime/metrics.token` owned by container UID 10001, mode 0400. Set `SENTINEL_METRICS_TOKEN_FILE=/run/sentinel/metrics.token` in host settings and recreate the API. The credential is separate from project ingest keys. The metrics endpoint returns 404 for invalid or missing access. The main Caddy proxy blocks `/internal/*`.
2. Provide an approved HTTPS Alertmanager-compatible webhook URL in `$SENTINEL_CONFIG/monitoring/webhook`. Use the same owner and file protections. Use an isolated receiver first. Create private directories `prometheus` and `alertmanager` under a persistent absolute `SENTINEL_MONITOR_DATA` path writable by container UID 10001. Review the [rules](../deploy/monitoring/sentinel.rules.yml) and [receiver](../deploy/monitoring/alertmanager.yml) before enabling delivery.
3. With the exported host settings, validate on the host. Start only when live notification delivery is authorized.

```sh
monitor=(docker compose --env-file /dev/null -f deploy/compose.monitoring.yaml)
"${monitor[@]}" config --quiet
"${monitor[@]}" up -d prometheus alertmanager
"${monitor[@]}" logs --tail=40 prometheus alertmanager
```

Prometheus reads `/internal/metrics` every 30 seconds on the Docker bridge. Retention is limited to seven days or 1 GB. Grafana is not required. Alerts cover scrape failure, worker availability, persistent queue delays, application disk pressure, high API pool usage, failed deliveries, stale backup markers and server errors. For off-site verification, configure its marker path. Recreate consumers after rotating bind-mounted credentials. A monitor on the same host cannot detect total host loss by itself. Use an independent uptime check for host and monitoring availability.

## Application logs and tracing

Production Compose sets `SENTINEL_JSON_LOGS=1` for bounded HTTP event fields and worker restart records. The groups are api, ingest and health. Values exclude raw paths, query strings, identities and request bodies. Keep proxy access logs off. Review logs from dependencies separately. The default Docker logs rotate locally. Set `SENTINEL_JOURNAL=1` for the release script to include the optional [journald override](../deploy/compose.journal.yaml) on a supported Linux Docker host with Compose 2.24.4 or later. This collects logs in the host journal. Configure retention and a trusted forwarding agent separately for cross-host aggregation.

For optional sampled request spans, set `SENTINEL_TRACE_ENDPOINT` to a trusted HTTPS OTLP HTTP/protobuf traces URL. Only a collector in the same network namespace can use loopback HTTP. The application samples ten percent of API requests with a bounded queue. Route groups and HTTP status are recorded. This exporter is separate from the project's JSON-only ingest endpoints. Never direct it back to SentinelAI. The HTTP duration histogram measures time to response headers.

## Mutual TLS collector route

The optional collector gateway listens only on host loopback port 9443. A remote collector needs a separately authorized private tunnel to that address. Keep the URL hostname consistent with the server certificate. No port is opened on the internet.

1. Supply `server.crt`, `server.key` and `collector-ca.crt` under `$SENTINEL_CONFIG/collectors` with UID 10001 access. Protect the private key. Use a dedicated certificate authority for clients and short-lived per-collector identities.
2. After validating the production network, start just the gateway with `"${monitor[@]}" --profile collectors up -d collectors`. It allows only POST requests to ingest and the three supported OpenTelemetry paths.
3. Keep `sentinel_outbox.py` alongside the current connector, stream or host scripts. Configure `SENTINEL_CLIENT_CERT`, `SENTINEL_CLIENT_KEY` and `SENTINEL_SERVER_CA` on the sender with paths to its certificate, private key and trusted server CA. Set the usual `SENTINEL_INGEST` HTTPS URL ending in `/api/ingest` and the service-specific `SENTINEL_KEY`. The client key must be service-owned and owner-only on Linux. Certificate authentication supplements the service key. Website probes never present the collector identity.
4. Test missing and valid certificates, wrong and valid project keys and a duplicate reading. The gateway does not change existing routes on the primary proxy. Restrict those separately if all senders must use certificates.

## Encrypted off-site copies

Initialize a dedicated remote restic repository outside the application host. Keep recovery credentials separately. Configure repository retention and restricted write access. On the backup host install restic, Python 3 and the [backup timer](recovery.md). Give the backup service access to a protected `/etc/sentinelai/offsite.conf` with absolute `RESTIC_REPOSITORY_FILE` and `RESTIC_PASSWORD_FILE` paths. Both files must have mode 0400 or 0600. Configure provider credentials through the approved secret mechanism.

Install [sentinel-offsite.conf](../deploy/systemd/sentinel-offsite.conf) as a drop-in under `/etc/systemd/system/sentinel-backup.service.d/` and reload systemd. The existing daily timer now also sends each verified dump to restic. It reads back that exact snapshot, compares SHA-256 and only then updates the separate off-site marker. A remote failure leaves the local backup intact and fails the scheduled job. Release-time backups remain local.

Set `SENTINEL_OFFSITE_STATUS` on a systemd API to the shared marker. On Compose publish only the marker under the mounted runtime directory and set `SENTINEL_CONTAINER_OFFSITE_STATUS` to the corresponding container path. Never mount the repository password or archive into the API. Test a full restore with an isolated recovery database using [the recovery runbook](recovery.md). Record both recovery duration and the most recent recoverable timestamp.
