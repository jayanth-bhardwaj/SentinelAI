# Real-project testing while SentinelAI is private

## Start with one application

A staging store, booking tool or task manager is enough for the first round. Choose an application you own or have permission to monitor. The most useful example has a sign-in page, a backend API, a database and a repeatable build. The language and framework are flexible. A static website alone can test uptime, but it cannot establish whether tracing, database metrics or security events work.

Keep the SentinelAI preview private. A website **being checked** needs an approved, publicly reachable HTTPS address for the built-in website probe. It can be a public status page belonging to a private application. Never publish a private database, internal admin route or customer data for this test.

For **pushed measurements**, the sender needs a route to SentinelAI. The preview's sign-in screen can block external collectors even with a valid project key. Use an authorized local collector in the same private environment or an approved private network route. Do not disable preview authentication or paste cookies into scripts. Without such a route, start with an authorized website check, CSV import and existing GitHub Actions history.

## What to bring and how to judge it

| Resource | Provide or configure | Evidence of success |
| --- | --- | --- |
| Website | One safe, public HTTPS path that returns a known status | Create a website project. Close its tab for two check intervals. Reopen and compare timestamps, status and latency with the site's own records. |
| Backend API | A few test routes with known status and duration. Supply sanitized structured events or supported OpenTelemetry JSON. | Match counts, errors and route timings for the same time window. Replay one event ID and verify that the count stays unchanged. |
| Login and protected action | A test account and sanitized authentication and authorization outcomes from the application's own logs | Check event categories and timestamps. Use a pre-recorded case that meets the configured policy to verify review and resolution. |
| MySQL or PostgreSQL | A test database and a read-only monitoring account on a collector host | Compare connection usage and response time with the source at the sampling time. The monitored database is separate from SentinelAI's own MySQL database. |
| GitHub Actions | One repository with recent completed workflows, preferably both successful and failed runs | Match reported outcomes and durations with the same workflow runs in GitHub. Check repeated imports for duplicates. |
| Host or Docker | A non-production VM or container you control | Compare CPU, RAM, disk or container readings with local tools over the same interval. Pause only the test collector to check silence detection and recovery. |
| Second service, optional | A worker or downstream API that receives a shared trace ID | Confirm the same request can be followed across the two services. Trace IDs must be propagated by the application. |
| Team and reporting | Two disposable user accounts, a test service and a reporting period with measurements | Verify viewer restrictions, revoke access and compare CSV and PDF totals with retained observations. Use an isolated mail destination if testing scheduled email. |

## Suggested order

1. Record a baseline from the source system, including timezone, timestamps and expected counts. Create a project and add its related resources under **Operations → Services**. Give each sender its own service key.
2. Verify a single measurement before enabling continuous collection. Compare one normal request and one already recorded error. Send only route templates, anonymous identifiers and event codes. Exclude credentials, raw request bodies and personal information.
3. Test retries and recovery on staging. Keep the main application running. Confirm the case opens after its configured deadline, acknowledge it and resume the test collector. Check the recovery event and confirm replay does not duplicate data.
4. Compare reports for the same period. For learning checks use at least 40 distinct dated readings from one eligible source and metric. Keep later observations separate for evaluating results.
5. Revoke temporary keys and test shares. Record expected versus observed results, the SentinelAI version, affected service and time window. Keep private logs out of issue reports.

The [monitoring guide](monitoring.md) describes connectors and measurement formats. The [operations guide](operations.md) covers structured events, supported OpenTelemetry records, alert thresholds and recovery. The [production guide](production.md) covers release diagnostics. No real customer data or public SentinelAI deployment is required for this plan.
