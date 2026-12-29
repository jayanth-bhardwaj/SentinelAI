# Service monitoring and response

An existing project is the first service in its own workspace. Its ID, live key, history, rules, models and shares stay in place. **Operations** brings together related services. The account Security Center still describes your SentinelAI account. **Operations → App security** describes events from your connected systems.

## Upgrade and deployment

Back up the database as described in [Recovery](recovery.md). From the repository root with the correct database selected, stop writers and workers for the migration. Run the following commands in the project's activated environment.

```sh
python -m pip install -r backend/requirements.txt
python -m alembic upgrade head
python -m alembic check
npm --prefix frontend ci
npm --prefix frontend run build
```

Restart the API and any separate worker with matching settings. Revision `d4a8b236f015` adds the heartbeat table for [production worker checks](production.md). Revision `cc71da6e3a09` adds nullable device, organization, quota and retention fields and indexes for session and administrative queries. Revision `b7c0e1150a12` adds [service reporting](reporting.md) and an incident time index. No recurring reports, team grants or age limits are enabled by migration. Downgrade removes these settings. Revision `ae34081bf573` adds nullable collector and response policy fields plus an index for each service’s arrival times. Allow time and free disk space to build the index. Downgrading this revision removes those settings and counters. Restore a verified backup to recover them. The previous revision `f2c41e7ac8db` adds a project parent relationship, operations settings, indexed deadlines and trace IDs, incident triage and a notification queue. Schema rollback refuses to discard existing service links. Preserve the database and restore the previous snapshot with matching code if a rollback is necessary. Do not run an earlier release against a populated service hierarchy.

Follow [Deployment](deployment.md) for worker startup. Scheduled work requires an awake server and worker. External collectors need a reachable HTTPS endpoint. Install the updated requirements on the API and worker for PDF generation. Run the collector on an authorized host with access to the resource.

## Workspace dashboard

Open **Dashboard** in the sidebar. Select a project, environment, health state or search term. Select a period to compare twelve equal time buckets against the preceding twelve. Counts use arrival times. Each event counts once, including retained historical imports. Requests count typed request events only. Security signals count security events and dependency advisories. A short retention period can reduce counts for older intervals. Layout preferences stay in that browser. Full screen expands the dashboard within the browser tab.

Health and case counts describe the present. Reporting means recent data with no open case. A service with an open case is degraded unless its reports are stale, overdue or paused, in which case it is disconnected. Unavailable means only historical data or no reports. A state is a summary of received evidence. Follow dependency links to investigate an individual service.

Choose **Open security cases** to filter to affected services and see the latest 200 open security cases across accessible projects. The queue suggests links inside the same project when an actor alias matches within 15 minutes or the same package, installed version and advisory are reported. These links require review. The project view retains the full active list.

## Organize a project

1. Open a project and select **Operations → Services → Add service**. Choose the environment, name, type and optional custom measure. An existing project defaults to the production label. Correct this under **Controls** if needed. The label is organizational and makes no changes to deployed infrastructure.
2. Select **Connect** for that service. Use the existing website, file, provider or ingest flow. Each service has independent credentials, rules, retention and history. Use separate keys for different machines or resources. All services and root projects count toward the 50-item account limit and need unique names for the account.
3. Choose **Controls → Depends on** to link resources in the same project. Arrows point toward the dependency. A circular link is rejected. The diagram displays the selected service and its direct neighbors. Filtering by environment hides other environments from the map.
4. Share from the parent project's Settings. An accepted viewer can read all current and future services, including incident reports and application security evidence. Only an eligible owner can change settings and triage cases. Assignment to an accepted member does not grant write privileges. To delegate incident notes or acknowledgement, use [team permissions](access.md#organization-and-teams). Revoke at the parent to remove access to every linked service.
5. Remove a service only if its data can be deleted. This removes its pending deliveries and dependency links. A parent cannot be deleted while linked services remain.

### Bulk creation and connector checks

1. Open **Dashboard → Connectors → Bulk onboarding** and select a project you own. Enter up to 20 comma-separated lines. Each line has a name, type, environment and optional metric, provider and target. For example, `Workers,server,staging,queue_depth` or `Cache,server,production,,docker,cache`. Avoid commas within values.
2. Preview to validate the definitions against the account limit and existing names. Confirm to create the services together in one database transaction. The parent’s accepted viewers will see the new services. Configure websites, files and keys individually.
3. Use **Define custom metric** before the first reading on an unbound service. Use a letter followed by letters, digits, dots, underscores or hyphens up to 48 characters total. Each service has one custom value series. Use a separate service for a different series.
4. Select **Connect** for provider setup. Before saving a new provider, you can generate a local connector JSON report and use **Check a local report before saving**. The server validates its structure, type, target and timestamps without binding or importing. A recent report shows sample freshness and any reported failure. This check cannot verify continuing provider access.
5. The owner sees collector version, last authenticated push, saved readings, duplicates and rejected OTLP records. Older or unidentified clients appear as custom. Versions are self-reported. A retry can update the last push without resetting a silence deadline. Unauthorized requests and fully rejected payloads do not change counters.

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

### Buffering and replay

Use the current `sentinel_outbox.py` alongside the collector. The existing `--outbox PATH` keeps one pending report. Alternatively use `--buffer PATH` with the host, provider or stream collector for up to 1,000 reports, each at most 16 KiB. Use a private local file per source with one process. Add `--push` for host and provider collectors. A transient network failure defers delivery. The next collection or restart retries in order, with backoff up to 60 seconds. A finite run exits with an error if reports remain. Restart with the original source, endpoint and key to replay. Drain the buffer before rotating keys.

The buffer stores readings on disk in plaintext. Protect the file and its directory. A full buffer stops collection before storing the new sample. Keep upstream data available for replay. A permanent rejection stops delivery so the rejected report can be investigated. Duplicates are recognized only while the original observations remain. Stale replays do not represent live recovery.

### Native OpenTelemetry receiver

Use OTLP over HTTP with JSON or protobuf (application/x-protobuf), known content length, no compression and a service Bearer key. Configure the proxy to pass only the intended receiver paths. Send at most 256 records and 256 KiB per request. Strip raw content and sensitive fields in the exporter. The receiver keeps a limited projection of each supported record.

| POST path | Accepted input |
| --- | --- |
| `/v1/traces` | HTTP server spans with trace ID, span ID, start and end times, route template and response status. |
| `/v1/metrics` | Unlabelled gauge points whose name exactly matches the service metric name. |
| `/v1/logs` | Timestamp and severity number 1–24. Optional attributes `sentinel.category` and `sentinel.code` supply a supported category and code. Log bodies are discarded. |

A successful response is an empty JSON object. Inspect `partialSuccess` for unsupported records. Protobuf, histograms, labelled series and arbitrary log text are outside this receiver’s scope. Keep timestamps precise. Duplicate identities combine type, timestamp, trace and the relevant span, gauge name or log classification. Matching log records in the same nanosecond can collapse into one.

## Alert handling

- The website interval defaults to one minute. Choose 1, 2, 5, 10 or 15 minutes. For push sources set a silence limit between 30 and 86,400 seconds. Watch API for generic, GCP or TCP pushes, provider for bound provider reports, or request, metric or log for the corresponding packet kind. Set zero to disable. Watch one expected source per service. Avoid silence deadlines on sporadic jobs.
- A missed deadline opens a reporting incident. A fresh, nonduplicate reading from the selected source closes it. A threshold incident still requires two healthy readings. Maintenance retains all cases, silences popups and external sends during the window and postpones escalation.
- **Response** includes active cases and the latest 50 closures. Assign a priority, responsible person, group, investigation and resolution. Linked cases are suggestions based on a shared group or a direct service dependency within 15 minutes. A link does not establish cause. Unacknowledged cases optionally escalate to P1 after a configurable number of minutes. The timer defaults to off.
- Security detections examine fresh observations from the same service and actor within five minutes. Five sign-in failures or three access denials, a success following three failures, changes of reported sign-in zone, privilege changes and policy violations can open cases. These are evidence to investigate. Security cases close with an owner-recorded resolution. Advisory tracking supports review, scheduling, application, verification and deferral. To close, record verification or a reason for deferring. The operator remains responsible for the change.

### Team response and case review

In **Operations → Controls → Response policy**, choose a team label and add active project members to a rotation in shift order. Enter the start in UTC and a shift duration of 1–168 hours. The schedule repeats continuously, skips removed or suspended people and assigns the current responder when a case opens. Before the start, or with no eligible responder, the case has no automatic assignee. Assignment does not change permissions or destinations.

Choose up to four steps with a wait, priority and optional reassignment. A step cannot reduce urgency. Steps override the single escalation timer for new incidents. Active cases keep the steps captured when they opened. Each delay starts at opening or at the preceding escalation. Acknowledgement or closure stops escalation. Existing destination channels handle escalation alerts. A cooldown can suppress external messages for a repeated warning of the same source, signal and subject after closure. Critical alerts and escalations still follow configured routing and maintenance rules.

The security thresholds above are defaults. The policy can change failure and denial counts, failures before a successful sign-in, and the actor correlation window. Security events must still arrive within five minutes. Thresholds affect subsequent detections. Policy changes are versioned and audited. Reload before saving if another edit has changed the version.

Expand a case under **Response** or **App security** to inspect its timeline and download a JSON report. Reports include investigation notes and evidence. Handle them as project data. The timeline includes the last 30 manual case updates, notes, acknowledgement, escalations and outcome. An open advisory can carry a UTC due date and verification evidence. Document the resolution and mark verification or deferral before closure. Generic dismissal cannot bypass security review. Restore the expected source or update the reporting policy to end a silence case.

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

Additional routes include `GET /api/dashboard?minutes=60` (5–10,080 minutes) and `GET /api/dashboard/security`. Under the project prefix, owners can use `POST /bulk-services` (preview defaults to true), `POST /metric`, `POST /validate-connector`, and `GET` or `POST /response-policy`. Fetch the policy and send the complete policy including its revision when saving. Project readers can download `GET /incidents/{iid}/report`.

The isolated HTTP tests in `backend/tests/test_operations.py` use disposable data and stubbed destinations. The browser flow in `frontend/tests/operations.py` expects a disposable running instance with local registration enabled. Neither requires a customer project.
