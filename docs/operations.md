# Service monitoring and response

An existing project is the first service in its own workspace. Its ID, live key, history, rules, models and shares stay in place. **Operations** brings together related services. The account Security Center still describes your SentinelAI account. **Operations → App security** describes events from your connected systems.

## Upgrade and deployment

Back up the database as described in [Recovery](recovery.md). From the repository root with the correct database selected, stop writers and workers for the migration. Run the following commands in the project's activated environment.

```sh
python -m alembic upgrade head
python -m alembic check
npm --prefix frontend ci
npm --prefix frontend run build
```

Restart the API and any separate worker with matching settings. Revision `f2c41e7ac8db` adds a project parent relationship, operations settings, indexed deadlines and trace IDs, incident triage and a notification queue. Schema rollback refuses to discard existing service links. Preserve the database and restore the previous snapshot with matching code if a rollback is necessary. Do not run an earlier release against a populated service hierarchy.

Follow [Deployment](deployment.md) for worker startup. Scheduled work requires an awake server and worker. External collectors need a reachable HTTPS endpoint. No extra backend packages are required. Run the collector on an authorized host with access to the resource.

## Organize a project

1. Open a project and select **Operations → Services → Add service**. Choose the environment, name, type and optional custom measure. An existing project defaults to the production label. Correct this under **Controls** if needed. The label is organizational and makes no changes to deployed infrastructure.
2. Select **Connect** for that service. Use the existing website, file, provider or ingest flow. Each service has independent credentials, rules, retention and history. Use separate keys for different machines or resources. All services and root projects count toward the 50-item account limit and need unique names for the account.
3. Choose **Controls → Depends on** to link resources in the same project. Arrows point toward the dependency. A circular link is rejected. The diagram displays the selected service and its direct neighbors. Filtering by environment hides other environments from the map.
4. Share from the parent project's Settings. An accepted viewer can read all current and future services, including incident reports and application security evidence. Only an eligible owner can change settings and triage cases. Assignment to an accepted member does not grant write privileges. Revoke at the parent to remove access to every linked service.
5. Remove a service only if its data can be deleted. This removes its pending deliveries and dependency links. A parent cannot be deleted while linked services remain.

## Send events

Use the service key as a Bearer credential on `POST /api/ingest`. The original single-event and provider formats still work. A structured packet contains 1–30 events and must fit within 16 KiB. Use a known content length. No cookies are needed. Generate unique IDs and reuse them only to retry delivery. Duplicates are recognized for the same service and event kind while retained.

The following example illustrates the packet format. Replace the timestamp with current Unix seconds and use your own opaque IDs. This example's old timestamp will not trigger a live incident.

```json
{
  "events": [
    {"kind":"request","event_id":"r-1","timestamp":1700000000,"route":"/orders/{id}","method":"GET","status":200,"latency_ms":84,"trace_id":"order-7","span_id":"s1"},
    {"kind":"log","event_id":"l-1","timestamp":1700000000,"trace_id":"order-7","code":"DB_WAIT","level":"warning","category":"database"},
    {"kind":"metric","event_id":"m-1","timestamp":1700000000,"value":12},
    {"kind":"security","event_id":"a-1","timestamp":1700000000,"event":"auth_failure","actor":"user-42","zone":"zone-a"},
    {"kind":"advisory","event_id":"d-1","timestamp":1700000000,"package":"example","installed":"1.0","fixed":"1.1","advisory":"ref-1","severity":"high"}
  ]
}
```

- Use route templates, opaque aliases and bounded event codes. Never send personal details, actual request paths with identifiers, headers, tokens or log messages. Trace, span, actor and zone labels accept 1–64 lowercase ASCII letters, digits, underscores and hyphens. Use `parent_span` for a parent span ID. See `backend/telemetry.py` for all field types and limits.
- **Performance** summarizes retained arrivals in the chosen window. Request rates divide the count by the whole window. Errors are HTTP status 400 and above. P95 is the nearest-rank 95th percentile. The route table shows the 30 busiest reported templates. Choose displayed widgets under Controls. A short retention limit can undercount a long window.
- **Event explorer** pages through retained data in groups of 200. Time filters use observation time, falling back to arrival for undated data. Select a trace ID to see matching records across the project. The sender must propagate that ID. A trace page is sorted by time, with older arrivals available on the next page.
- **App security** groups the last 24 hours of retained security and advisory arrivals and reports unresolved cases across the project. Download the JSON report to keep a snapshot. An empty feed does not establish that the service is secure.

## Optional stream adapters

Download `sentinel_stream.py`, `sentinel_connect.py` and `sentinel_outbox.py` from **Operations → Services**. Keep them together. Use Python 3.12 and set `SENTINEL_INGEST` and `SENTINEL_KEY` through a protected configuration mechanism. Never put a key in command arguments. Run `python sentinel_stream.py --help` to inspect supported inputs. The following arguments go after the script name.

| Arguments | Source and measurement |
| --- | --- |
| `jsonl` | Read one approved structured event per input line. Pipe your log processor into stdin. Include kind, timestamp, event_id and the appropriate fields. |
| `otlp` | Read one OTLP JSON trace export per line. Select HTTP server spans with a route template and response status. No raw span dump is uploaded. This adapter reads stdin and does not run a network receiver. |
| `osv` | Read a supplied OSV-Scanner JSON report from stdin. Submit listed package advisories at import time. Unknown severity is marked unknown. No scanning, installation or patch execution occurs. |
| `prometheus 'up{job="checkout"}'` | Set SENTINEL_PROMETHEUS to a trusted server base URL and optionally SENTINEL_PROM_TOKEN. The instant query must return one numeric series. |
| `kubernetes shop/checkout` | Read a named pod with kubectl and report the total container restart count. Use an authorized read-only context. |
| `gcp project-name:123456789` | Google Compute Engine CPU percent from Cloud Monitoring. Requires an authenticated gcloud CLI and the numeric instance ID. |
| `redis connected_clients` | Numeric INFO field. Set SENTINEL_REDIS_HOST, optional SENTINEL_REDIS_PORT and REDISCLI_AUTH. Local connections use redis-cli. Remote connections need the Python redis library and SENTINEL_REDIS_CA for verified TLS. |
| `mysql shop` or `pgsql shop` | Follow the database alias and TLS instructions in [Monitoring](monitoring.md). Reports MySQL running threads or active PostgreSQL sessions excluding the collector. |
| `tcp billing.internal:443` | Check TCP connection success and latency for one authorized dependency. A successful connection does not validate the application response. |

For polled sources, add `--watch --interval 60` to repeat, with a minimum interval of ten seconds. Add `--outbox PATH` for one durable pending report per collector process. Use the same target and configuration after restart. This does not buffer a full input stream. Use a supervised source that can replay unsent records. A provider rejection or malformed input may stop the command. No provider credentials belong in project settings.

## Alert handling

- The website interval defaults to one minute. Choose 1, 2, 5, 10 or 15 minutes. For push sources set a silence limit between 30 and 86,400 seconds. Watch API for generic, GCP or TCP pushes, provider for bound provider reports, or request, metric or log for the corresponding packet kind. Set zero to disable. Watch one expected source per service. Avoid silence deadlines on sporadic jobs.
- A missed deadline opens a reporting incident. A fresh, nonduplicate reading from the selected source closes it. A threshold incident still requires two healthy readings. Maintenance retains all cases, silences popups and external sends during the window and postpones escalation.
- **Response** includes active cases and the latest 50 closures. Assign a priority, responsible person, group, investigation and resolution. Linked cases are suggestions based on a shared group or a direct service dependency within 15 minutes. A link does not establish cause. Unacknowledged cases optionally escalate to P1 after a configurable number of minutes. The timer defaults to off.
- Security detections examine fresh observations from the same service and actor within five minutes. Five sign-in failures or three access denials, a success following three failures, changes of reported sign-in zone, privilege changes and policy violations can open cases. These are evidence to investigate. Security cases close with an owner-recorded resolution. Advisory tracking supports review, scheduling, application, verification and deferral. To close, record verification or a reason for deferring. The operator remains responsible for the change.

## External delivery

Notifications are opt-in and require operator setup. Configure the API and workers with the same secret-backed `SENTINEL_DESTINATIONS` JSON object. Its outer keys are decimal account owner IDs. Each value maps an allowed channel name to one approved destination. Use `email` for a recipient address, `slack` for an incoming webhook, `teams` for an Adaptive Card compatible workflow, and `webhook` for a JSON receiver. Only channel names are shown to the owner. Provision trusted HTTPS endpoints on port 443 and enforce outbound restrictions at the deployment boundary. HTTP redirects are not followed.

For email configure `SENTINEL_SMTP_HOST`, `SENTINEL_SMTP_FROM` and optionally `SENTINEL_SMTP_PORT` (default 465), `SENTINEL_SMTP_USER` and `SENTINEL_SMTP_PASSWORD`. The client uses implicit TLS. Restart affected processes and enable channels in Controls. A critical-only preference also permits escalation notifications. Inspect delivery outcomes there.

The queue is transactional and attempts delivery up to five times. Retries use increasing delays. A worker can reclaim an interrupted delivery after 90 seconds. Delivery can happen more than once. JSON receivers should deduplicate by delivery ID. The payload contains service and incident IDs, severity, signal, event, creation time and delivery ID. No notes or raw evidence are included. Terminal delivery records expire after 30 days.

## API map

The following routes use `/api/projects/{pid}` as their prefix. Session access, the existing write header and owner checks apply. See `backend/main.py`, `backend/operations.py`, `backend/delivery.py` and `backend/security_events.py`.

| Method and suffix | Purpose |
| --- | --- |
| POST /services | Root owner creates a service with environment and nested project fields. Returns the new project with status 201. |
| GET /operations | Read service map, settings and recent cases. The owner also sees assignment choices and delivery status. |
| POST /operations | Owner replaces service controls. Submit the complete settings object. Omitted fields revert to defaults. |
| GET /window | Per-service performance. The minutes parameter accepts 1–10,080. |
| GET /explore | Filter by start, end, origin, route, trace, all_services and before. Use the next cursor for older arrivals. |
| GET /posture | Read the project security report. |
| POST /incidents/{iid}/triage | Owner updates case priority, assignment, group, cause, resolution and optional patch and close fields. |

The isolated HTTP tests in `backend/tests/test_operations.py` use disposable data and stubbed destinations. The browser flow in `frontend/tests/operations.py` expects a disposable running instance with local registration enabled. Neither requires a customer project.
