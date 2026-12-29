# Private staging integration

Use this path for a team-owned test deployment. Source inspection proposes services. Actual monitoring starts when a running application or collector delivers data. Never put keys in a repository URL, browser inventory, image or command line.

## Review a repository

In Projects, paste a GitHub repository URL and choose **Inspect public repository**. The server makes unauthenticated requests to api.github.com for the default branch tree and up to six ordinary dependency or Compose files. Each file is limited to 128 KiB. Symlinks are ignored. Truncated results are marked partial. The scanner runs no repository code. A dependency is evidence to review, not proof of a running service.

For a private checkout, download the scanner in **Discover services from a repository**. Run it locally in a trusted checkout and select the resulting JSON in your browser.

```sh
python /opt/sentinel-agent/sentinel_discover.py . > inventory.json
```

Only technology labels and a partial flag appear in the file. Review the proposed services, deselect irrelevant sources, and choose a unique prefix. Creation is atomic. The first selection becomes the parent and the rest become staging services. No site checks or deployments run at this step. A private repository can use the existing local GitHub connector for build results.

## Private receiver

For an existing private server, upgrade the server and frontend together. For a new isolated stack, use Compose 2.24.4 or newer and the production image. Follow the [production setup](../deploy/compose.production.yaml) for separate runtime and migration database accounts. Use a dedicated staging MySQL database, a pinned SENTINEL_IMAGE, and a private SENTINEL_CONFIG directory. The overlay keeps secure cookies, disables public port publishing, uses a separate network and gives Caddy a local certificate. Never run the base compose file alone for this setup.

```sh
export SENTINEL_DOMAIN=localhost SENTINEL_REGISTRATION=closed
private_stack() {
  docker compose --env-file /dev/null -f deploy/compose.production.yaml -f deploy/compose.private.yaml "$@"
}
private_stack config --quiet
plan=$(private_stack run --rm -T migrate python -m backend.release plan)
printf '%s\n' "$plan"
# Review the migration plan and take a backup before applying the approved migration.
private_stack run --rm -T migrate python -m backend.release apply --expected "$plan"
private_stack up -d worker api proxy
private_stack ps
private_stack cp proxy:/data/caddy/pki/authorities/local/root.crt ./staging-ca.crt
curl --cacert ./staging-ca.crt https://localhost:8443/api/ready
```

The only published port is 127.0.0.1:8443. Use an authenticated private tunnel for remote access. Verify the certificate authority fingerprint on the host and trust that root only in the intended clients. Keep the signing key private. The API needs its worker and database. Provision a member using the existing account process before onboarding. A persistent host, restart policy, database backups and stable storage are required for continuous use.

## Connect an ASGI application

ASGI is the Python interface used by FastAPI and other asynchronous web frameworks. Download sentinel_agent.py and sentinel_connect.py from Connector manager into a trusted directory on the application host. Add sentinel_outbox.py when using client certificates. Python 3.12 is recommended. For each service, issue its own key in Connect. Use an empty private directory for each queue. Never share one queue between sources. Files must be owned by the process user with mode 0600.

On the test store API, run the application's usual database migrations first, then start the wrapper in the application's virtual environment. Pass the real application module and object name via SENTINEL_ASGI. The API needs no SentinelAI key.

```sh
export PYTHONPATH=/opt/sentinel-agent
export SENTINEL_ASGI=app.main:app
export SENTINEL_PROFILE=store
export SENTINEL_QUEUE=/var/lib/sentinel-agent-requests/events.sqlite
uvicorn sentinel_agent:create_app --factory --host 127.0.0.1 --port 8000
```

The wrapper captures only the matched route template, method, status, duration, timestamp, event ID and an optional 32-character hexadecimal response trace ID. It ignores readiness, health and metrics routes. Unmatched routes use a constant label. Checkpoints are written after request processing. Queue failures are logged locally and leave the application response intact. Run a single sender per queue. The API and request sender must run under the same OS account to share this file. For generic applications omit SENTINEL_PROFILE. Do not also export the same requests through OTLP.

Configure the request sender in a separate process with the same queue, SENTINEL_INGEST set to https://localhost:8443/api/ingest and SENTINEL_KEY_FILE pointing to the API service key. Use SSL_CERT_FILE for the verified private CA bundle when needed. Plain HTTP is restricted to loopback. Run `python sentinel_agent.py requests`. For an existing OpenTelemetry exporter, the alternative endpoints accept uncompressed OTLP/HTTP JSON or protobuf with a service Bearer key. No gRPC receiver is included. See [operations](operations.md).

## Connect Staging Store transactions

Use this adapter only for the compatible Staging Store schema. Review [the SQL view](../frontend/public/sentinel_store.sql) as database owner and install it in a dedicated staging database. It joins receipt jobs to orders without selecting customer fields, audit details or payment credentials. Grant a dedicated unprivileged monitoring role schema usage and SELECT on public.sentinel_store_events only. Qualify the database explicitly. Verify it cannot read the source tables. Keep the store worker running and route test mail to a private sink.

Install sentinel_store.py alongside the agent and install psycopg 3 in its environment. Set the following for the Transactions sender.

| Setting | Value |
| --- | --- |
| SENTINEL_INGEST | Same private ingestion URL |
| SENTINEL_KEY_FILE | Separate Transactions key file |
| SENTINEL_QUEUE | /var/lib/sentinel-agent-store/events.sqlite |
| SENTINEL_STORE_DSN_FILE | File containing the read-only PostgreSQL connection string. For remote hosts set sslmode=verify-full and supply the trusted CA |
| SENTINEL_ALIAS_FILE | File with at least 32 random secret bytes, unique per store. Preserve across restarts |

Run `python sentinel_agent.py store`. The first run reads the view's retained history. Use a staging-only view or restrict its rows before granting access. Order IDs and event IDs become keyed aliases before leaving the host. The local cursor and queue advance together. The adapter rechecks the last 500 audit IDs for late commits. Longer overlapping writes or removed audit history can leave gaps. Reconcile with the store before relying on the counts.

In Operations, review endpoint performance on the API and transaction events on Transactions. In Explore, select a business event and choose **Order history**. Follow a trace across related services when the API and audit record use the same trace ID. A receipt can still join by order alias when it has no HTTP trace. There is no automatic database query tracing.

The store profile marks a cookie-free GET /auth/me returning 401 as signed out, and a POST /orders/{order_id}/pay returning 402 as a card decline. Expected outcomes retain their status and count separately in performance views and reports. Generic requests, expired sessions and 5xx responses still count as errors. Business event totals count occurrences, including retries. A decline may leave stock reserved until payment, cancellation or expiration.

## Recovery and stability

Install [the systemd template](../deploy/systemd/sentinel-agent@.service) on the collector host with a dedicated user, /opt/sentinel-agent/venv and root-managed configuration files /etc/sentinel-agent/requests.conf and /etc/sentinel-agent/store.conf. Use one setting per line. Supply separate readable key files. For the request instance override User to the application account if needed. Start this instance before the wrapped API so its state directory exists.

```sh
systemctl daemon-reload
systemctl enable --now sentinel-agent@requests sentinel-agent@store
systemctl status sentinel-agent@requests sentinel-agent@store
```

Each sender stores up to 10,000 events and resends unacknowledged batches with their original IDs. A full request queue drops new samples and increments a counter. Disk errors may prevent even that counter from updating. Check logs as well as `python sentinel_agent.py status` with the correct SENTINEL_QUEUE. Permanent configuration errors need operator attention. Drain before rotating a key or changing endpoint. Stop the sender, revoke the old key, provision a new queue, then switch both writer and reader. Replaying audit history deduplicates only while the receiving project retains those event IDs.

Run [the stability check](../deploy/soak.py) as an account with read access to both queues. Set SENTINEL_READY and STORE_READY to approved readiness URLs, plus REQUESTS_QUEUE and STORE_QUEUE to the respective absolute paths. Use a protected persistent directory. Generate approved sandbox activity during the run.

```sh
python deploy/soak.py --hours 24 --state /var/lib/sentinel-tests/day-one.jsonl
```

Use --once for a single observation. The same command resumes the same run. Choose 24–72 hours and a new state file for each run. One-minute samples capture readiness, queue depth, heartbeat, audit polling, drops and last delivery times. A pass needs the full interval, no unhealthy samples, no gap above two minutes, both senders delivering during the window, and drained queues at the end. An interrupted or partial run is not a pass. This checks transport and readiness. Separately compare orders, payments and test receipts with reports.

To disconnect, return the API to its original startup command, stop both senders and revoke their service keys. Revoke view access if no longer needed. Stop the private stack with `private_stack stop` to preserve volumes.
