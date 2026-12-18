# Connect your own work

Sign in with a registered account. Each project belongs to one account. Type part of a task, such as `web`, `cpu` or `git`. Click a suggestion or use the arrow keys and Enter. Escape dismisses the list. Use **Suggest setup** for a plan covering multiple topics. The description in that box stays in the browser. The suggestions do not access a website, source repository, or cloud account.

| Work | What you can see | What to supply |
|---|---|---|
| Web app or API | Measured response times, HTTP results, failed checks | A safe health endpoint you are authorized to read, or exported HTTP observations |
| Host | CPU and memory averages and time trends | Percentages from your host monitoring agent or the Python collector |
| Deployments | Outcomes and elapsed time | CI job records, with outcome mapped to level and duration in milliseconds |
| Logs | Recognized severity and error counts | Structured events or text lines with supported severity labels |
| Other work | A custom numeric metric, summary and history | A numeric field, the unit and ideally the time of observation |

A single probe measures its own request. Fleet-wide throughput or historical availability cannot be inferred from that result. Container readings from psutil may reflect the host. Prefer container-specific metrics for precise resource limits.

## Automatic website checks

Enter your domain or a full public HTTPS address in Projects and select **Set up website monitoring**. For an existing Website or API project, open **Connect**. Use a read-only page you have permission to monitor. The address is saved in the project. Keep secrets out of the hostname and path. Only standard HTTPS on port 443 is supported, without IP literals, credentials, query strings or fragments.

Confirm permission and choose **Verify and create project** or **Verify and connect**. The server verifies DNS, public addressing, TLS and an HTTP response. A connection failure leaves setup open for correction. An HTTP error is a real observation and appears on the dashboard. The permission checkbox is a user declaration. It does not establish domain ownership.

The server sends a GET about once a minute while running, even with the tab closed. The private cloud preview sleeps during inactivity. Missed samples are not filled in. Use an always-on installation for continuous checks. Pause, resume or request an earlier check from **Overview**. To change the address, pause the old project and create a new one so their histories stay separate.

Response time includes DNS, connection setup, network proxy overhead and response headers. It excludes page rendering. Checks discard the body and never follow redirects. The website panel shows the fraction of visible website checks with a 2xx response, including failures in the denominator. Other cards include all project sources. A website check cannot reveal host CPU, memory, private logs or other users’ experience.

When upgrading an existing installation, run `python -m alembic upgrade head` before starting the API. Keep FastAPI lifespan enabled. Direct connections use an address validated on each check. If HTTPS_PROXY is set, use only a trusted HTTP CONNECT proxy that enforces public destinations on resolution and adds no credentials. Restrict outbound access at the network boundary as well. Each API process limits website setup and controls to 12 requests per account per minute.

## Alerts and incidents

Open **Incidents → Edit rules** in a project. The default rules apply to new live readings as soon as the updated server starts. Changes apply to future triggers. Each active incident keeps its original threshold until recovery or dismissal.

| Signal | Default trigger | Severity |
|---|---|---|
| Failure | HTTP 400 or higher, a failed website request, or an error or critical event | Critical |
| Response time | At least 2,000 ms | Warning |
| CPU or memory | At least 90% for the corresponding metric | Warning |
| Custom measurement | Disabled until you set a numeric threshold | Warning |

The default trigger is two consecutive breaches, configurable from one to five. Blanking a numeric field turns off new alerts for that metric. Each project tracks website and ingest API readings independently. Use a separate project for each monitored service. The ingest API treats all producers using the same project key as one stream.

- Only new live readings with the relevant metric count. File imports, retries with the same retained event ID, older out-of-order samples, future samples and readings over five minutes old cannot trigger or clear an incident. Equal timestamps use arrival order. A gap over five minutes resets a partial streak. Choose a reporting interval below five minutes.
- A breach opens one incident per signal and source once the trigger count is reached. Repeated breaches update the evidence. Missing data never counts as healthy. Two consecutive healthy samples for that signal and source close the incident as **Recovered**. Lack of data alone does not trigger an outage alert.
- **Alert inbox** lists all active incidents and 50 recent closures. The project tab includes 100 recent closures, evidence and notes. The owner can mark notifications read, acknowledge active incidents, record notes or dismiss with a reason. Dismissal is separate from verified recovery. Fresh breaches can open a new incident. Do not include secrets or personal data in notes.
- The server records incident updates while running, including when the browser is closed. The dashboard polls every ten seconds. **Enable desktop alerts** is optional for the current tab, subject to browser permission, background throttling and tab lifetime. Desktop alerts can expose project names on the device. There is no email, SMS or offline push delivery.
- The workspace audit log records rule changes and incident actions. Deleting the project removes its incident history, evidence and notes. Audit summaries remain.

The authenticated project GET returns `rules`, `incidents` and a workspace-wide `notifications` summary. POST the complete rules object to `/api/projects/{id}/rules`. POST an `action` of `read`, `acknowledge`, `note` or `dismiss` to `/api/projects/{id}/incidents/{incident_id}`. The last two actions require a `note` of up to 500 characters. Use the same session and X-Sentinel header as other project changes. Ingest keys cannot read or manage incidents.

## File import

Use **Inspect a file** to review a CSV, TSV, JSON array of flat records, JSONL, NDJSON, LOG or TXT file. Limits are 2 MB, 1,000 rows and 80 selectable columns. Export a spreadsheet to CSV first. Code archives and documents are not runtime data. Keep credentials, personal data and confidential information out of the development preview.

Review the suggested mapping and units. Only the mapped numbers, approved severity labels, timestamps and project details are submitted. The filename suggests a project name, which you may change. Skipping all measurements in a row excludes it. A row without a timestamp counts toward summary statistics and is omitted from the trend. Use Unix seconds or milliseconds, ISO dates or timezone-qualified ISO timestamps. The service stores second precision. Importing the same normalized batch in the same order skips duplicates while retained. Reordered or overlapping batches may duplicate observations.

The dashboard refreshes every ten seconds when visible and shows the latest 1,000 received records from a maximum of 10,000 per project. The error count includes HTTP status 400 and above, error and critical outcomes. An event with both is counted once. An API feed with no report in five minutes is labeled stale. Imported data is labeled separately. Projects can be permanently deleted under Settings. The account audit trail retains project IDs and action summaries.

## Collect measurements

Download the Python collector from Connect. Run it where you have permission to monitor the target. It accepts HTTPS endpoints without credentials, fragments or query strings, plus loopback HTTP for local checks. It does not follow redirects. Use a safe read-only health endpoint. The collector only records status, response time and observation time, or an error outcome if the network fails.

```powershell
$env:SENTINEL_TARGET = "https://your-service.example/health"
python sentinel_collector.py http --count 5 --interval 10 --out health.csv
```

For host readings run the following on that host.

```powershell
python -m pip install psutil
python sentinel_collector.py host --count 5 --interval 10 --out host.csv
```

Import the resulting file through the browser. Output files must have a new filename. Sampling runs on the machine that launches the collector and uses some resources there.

## Continuous reporting

The Codex private preview requires browser authentication and is unsuitable for unattended agents. Deploy to a stable HTTPS origin accessible to the sender. Create the project and key on that same installation. The key is shown once. Keep it out of source, browser code, logs and command history. Set SENTINEL_KEY via a secret manager. Set SENTINEL_INGEST to the full HTTPS address ending in /api/ingest. Run the collector with `python sentinel_collector.py http --push --count 0 --interval 60` or replace http with host. Stop with Ctrl+C. It exits on failed delivery. Supervision and retries are the operator’s responsibility.

For custom integrations send a JSON POST to /api/ingest with Authorization set to Bearer followed by a space and the project key. Requests are limited to 4 KiB. Use one stable event_id per measurement, reusing it for retries only. Omit timestamp to use server receipt time, or supply Unix seconds. Supply at least one measurement.

| Field | Accepted value |
|---|---|
| event_id | Required string of 1 to 96 characters |
| timestamp | Nonnegative integer, at most five minutes ahead |
| status | HTTP status 100 through 599 |
| latency_ms | Nonnegative number through 86,400,000 |
| cpu_pct, memory_pct | Percentages from 0 through 100 |
| level | ok, info, warning, error or critical |
| value | Custom number from -10^15 to 10^15 |

The API returns accepted and duplicate counts. Keys can only write to one project. Replace or revoke a key from Connect to stop its future use. New users are Members. Members, Analysts and Administrators can manage their own projects. Viewer accounts remain read-only. The separate demo is the only place that accepts simulations.

## Before production

Use separate application and migration credentials, operator-controlled signup, rate limits and quotas at the ingress, centralized secret management, TLS, backups with a restore test, monitoring, and a review of session handling. The current implementation is a single-owner pilot without team sharing, enterprise single sign-on, automatic remediation, alert delivery or a hosted uptime guarantee.
