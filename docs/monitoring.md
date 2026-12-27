# Connect your own work

Sign in with a registered account. Each project belongs to one account. Type part of a task, such as `web`, `cpu` or `git`. Click a suggestion or use the arrow keys and Enter. Escape dismisses the list. Use **Suggest setup** for a plan covering multiple topics. The description in that box stays in the browser. The suggestions do not access a website, source repository, or cloud account.

| Work | What you can see | What to supply |
|---|---|---|
| Web app or API | Measured response times, HTTP results, failed checks | A safe health endpoint you are authorized to read, or exported HTTP observations |
| Host | CPU, memory, disk space and network throughput | Host measurements from the Python collector or ingest API |
| Deployments | Outcomes and elapsed time | CI job records, with outcome mapped to level and duration in milliseconds |
| Logs | Recognized severity and error counts | Structured events or text lines with supported severity labels |
| Other work | A custom numeric metric, summary and history | A numeric field, the unit and ideally the time of observation |

A single probe measures its own request. Fleet-wide throughput or historical availability cannot be inferred from that result. Container readings from psutil may reflect the host. Prefer container-specific metrics for precise resource limits.

## Database, cloud, GitHub and Docker connectors

Type a source name such as `postgres`, `github`, `azure`, `rds` or `docker` in Projects and select a suggestion. Pick **Set up**, confirm the data source, then supply the resource name. You can also open **Connect** on an unconfigured Builds and deployments or Server or container project. The saved provider and resource label are fixed to keep histories separate. A saved configuration alone does not verify access.

| Provider | Resource example | Measurements | Access |
|---|---|---|---|
| GitHub Actions | `owner/repository` | Outcomes and approximate elapsed seconds for up to 30 recent completed runs across workflows | Public browser fetch, or GitHub CLI with Actions read access |
| AWS CloudWatch | `us-east-1:i-0123456789abcdef0` | Five-minute average EC2 CPU utilization for the last two hours | AWS CLI with an authorized profile and `cloudwatch:GetMetricStatistics` |
| Amazon RDS | `us-east-1:orders-prod` | Five-minute average instance CPU over the last two hours | AWS CLI with CloudWatch read permission |
| Azure VM | `production:api-vm` | Five-minute average VM CPU over the last two hours | Azure CLI with the correct active subscription and permission to read metrics |
| MySQL or PostgreSQL | `orders-prod` | Connection usage, latency, successful or failed probe | Matching Python driver and monitoring credentials |
| Docker | `checkout-api` | Container state, health if configured, CPU divided by Docker host logical cores and memory as a percentage of the container limit | Docker CLI with access to the intended Docker context |

### Database monitoring

Choose MySQL or PostgreSQL and enter a local alias such as `orders-prod`. Install the appropriate driver on the collector machine with `python -m pip install "PyMySQL[rsa]"` or `python -m pip install "psycopg[binary]"`. Configure a dedicated monitoring account that can connect to the chosen database and read aggregate session statistics. The probe does not query application tables. Provide the following settings to the local process through your secret manager.

| Variable | Use |
|---|---|
| SENTINEL_DB_ALIAS | Exact alias saved on the project |
| SENTINEL_DB_HOST | Hostname or PostgreSQL socket directory |
| SENTINEL_DB_PORT | Optional port, defaults to 3306 or 5432 |
| SENTINEL_DB_NAME | Database to connect to |
| SENTINEL_DB_USER, SENTINEL_DB_PASSWORD | Monitoring identity and secret |
| SENTINEL_DB_CA | Trusted CA file required for remote TLS with host verification |

The MySQL probe divides Threads_connected by max_connections. PostgreSQL counts client backends in pg_stat_activity against max_connections. These instance-wide values include the probe itself and may include reserved slots in the denominator. Latency measures connection setup and the aggregate queries. A failed check sends a timestamp, event ID and error level. Check permissions and TLS as well as database health. The optional **DB connections (%)** alert starts disabled. Never supply a database URL, password or customer name as a project alias.

### Collect a snapshot

For public repositories, choose **Fetch public runs** under Connect. The server requests that repository path from api.github.com without passing user credentials. It checks that every run belongs to the configured public repository. Review and import the results. Private repositories and networks blocking the GitHub API can use the local collector. GitHub results exclude skipped, cancelled and neutral runs. Elapsed seconds use the difference between run start and last update, so later edits may affect the estimate.

For all providers, download `sentinel_connect.py` from Connect. Use Python 3.11 or newer on a trusted machine with the relevant CLI or driver configured. Choose one command and replace the example target. The CLI reads provider credentials from its usual environment. Never paste tokens into project fields. Docker daemon access is privileged. CloudWatch requests may incur charges.

```sh
python sentinel_connect.py github owner/repository
python sentinel_connect.py aws us-east-1:i-0123456789abcdef0
python sentinel_connect.py docker checkout-api
python sentinel_connect.py rds us-east-1:orders-prod
python sentinel_connect.py azure production:api-vm
python sentinel_connect.py mysql orders-prod
python sentinel_connect.py pgsql orders-prod
```

In the same project's **Connect** tab select the generated JSON file and choose **Import snapshot**. Reports contain the provider, resource label, normalized readings and event identifiers. Keep them private. Files are never overwritten. Use `--out another.json` for subsequent collections. File imports do not affect incidents.

### Push live readings

On a reachable deployment set `SENTINEL_INGEST` to its HTTPS /api/ingest endpoint and provide `SENTINEL_KEY` using a secret manager. Append `--push` to deliver once, or `--push --watch` for continuous monitoring. The collector checks every minute for database probes, GitHub and Docker and every five minutes for AWS and Azure. Stop with Ctrl+C. Supervise it for restart after failures.

The provider connector retries disconnects and HTTP 408, 429, 500, 502, 503 and 504 using the same report and event IDs. A single push makes up to three attempts. Watch mode retries with delays of 2 to 60 seconds and retries provider command timeouts after one minute. It keeps one pending report in memory and pauses sampling until delivery succeeds. Without the optional outbox, stopping the process loses that pending report. Invalid keys, invalid acknowledgements and other command failures stop the connector. Download the updated script from **Connect** to get this behavior.

The private cloud preview is suitable for snapshot import only for these connectors. It requires a signed-in browser session.

Project keys are write-only. Report labels must match the saved provider and resource, but are supplied by the sender. Use one trusted source per project. Repeated retained IDs are skipped across snapshot and live delivery. The browser report endpoint is `POST /api/projects/{id}/report`. Both it and live ingestion accept the collector's report format. Data from CLI tools is normalized before upload. GitHub workflow logs, credentials and raw process information are excluded.

The live alert engine tracks connector readings separately from generic API and website data. For CloudWatch and Azure Monitor, SentinelAI allows up to 15 minutes of delay and 15 minutes between points. GitHub uses the standard five-minute freshness window for each incoming event, with no gap reset between runs. A new GitHub project defaults to one breach for alerting. Two healthy results still confirm recovery. A Docker health status of `starting` resets the failure and recovery counts. An existing failure incident stays open until two consecutive healthy checks arrive. All workflows in a repository share this stream. Polling can miss runs in busy repositories. An idle repository, a missing resource or a stopped collector is not itself an incident.

## Account security

**Security Center** shows the last 30 account events, failed sign-ins over 24 hours, active sessions other than the current one and projects with active ingest keys. Three failed password checks against your SentinelAI username within ten minutes display a warning on this page. The counts begin after deployment. **Sign out other sessions** invalidates other active browser sessions and keeps this session and ingest keys intact. Select a project to rotate or revoke its key. This screen covers the signed-in account only. External application security events need their own event sources and detection rules.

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
| Disk, network in or network out | Disabled until you set individual thresholds | Warning |
| Custom measurement | Disabled until you set a numeric threshold | Warning |

The default trigger is two consecutive breaches, configurable from one to five. New GitHub connectors use one breach by default. Blanking a numeric field turns off new alerts for that metric. Each project tracks website and ingest API readings independently. Use a separate project for each monitored service. The ingest API treats all producers using the same project key as one stream.

- Only new live readings with the relevant metric count. File imports, retries with the same retained event ID, older out-of-order samples, future samples and readings over five minutes old cannot trigger or clear an incident. Equal timestamps use arrival order. For generic ingestion and website checks, a gap over five minutes resets a partial streak. See the provider exceptions above. Choose a reporting interval below five minutes.
- A breach opens one incident per signal and source once the trigger count is reached. Repeated breaches update the evidence. Missing data never counts as healthy. Two consecutive healthy samples for that signal and source close the incident as **Recovered**. Lack of data alone does not trigger an outage alert.
- **Alert inbox** lists all active incidents and 50 recent closures. The project tab includes 100 recent closures, evidence and notes. The owner can mark notifications read, acknowledge active incidents, record notes or dismiss with a reason. Dismissal is separate from verified recovery. Fresh breaches can open a new incident. Do not include secrets or personal data in notes.
- The server records incident updates while running, including when the browser is closed. The dashboard normally polls every ten seconds and lets slow requests finish. After failures it retains the previous readings and waits 20, 40 and then 60 seconds between attempts. **Retry** or a browser reconnection can trigger an earlier refresh. **Enable desktop alerts** is optional for the current tab, subject to browser permission, background throttling and tab lifetime. Desktop alerts can expose project names on the device. There is no email, SMS or offline push delivery.
- The workspace audit log records rule changes and incident actions. Deleting the project removes its incident history, evidence and notes. Audit summaries remain.

The authenticated project GET returns `rules`, `incidents` and a workspace-wide `notifications` summary. POST the complete rules object to `/api/projects/{id}/rules`. POST an `action` of `read`, `acknowledge`, `note` or `dismiss` to `/api/projects/{id}/incidents/{incident_id}`. The last two actions require a `note` of up to 500 characters. Use the same session and X-Sentinel header as other project changes. Ingest keys cannot read or manage incidents.

## File import

Use **Inspect a file** to review a CSV, TSV, JSON array of flat records, JSONL, NDJSON, LOG or TXT file. Limits are 2 MiB, 1,000 rows and 80 selectable columns. Both project creation and file import accept up to 2 MiB of mapped JSON. Configure your reverse proxy to allow this size on those two routes. Export a spreadsheet to CSV first. Code archives and documents are not runtime data. Keep credentials, personal data and confidential information out of the development preview.

Review the suggested mapping and units. Only the mapped numbers, approved severity labels, timestamps and project details are submitted. The filename suggests a project name, which you may change. Skipping all measurements in a row excludes it. A row without a timestamp counts toward summary statistics and is omitted from the trend. Use Unix seconds or milliseconds, ISO dates or timezone-qualified ISO timestamps. The service stores second precision. Importing the same normalized batch in the same order skips duplicates while retained. Reordered or overlapping batches may duplicate observations.

The dashboard refreshes every ten seconds when visible and shows the latest 1,000 received records from a maximum of 10,000 per project. The error count includes HTTP status 400 and above, error and critical outcomes. An event with both is counted once. An API feed with no report in five minutes is labeled stale. Imported data is labeled separately. Projects can be permanently deleted under Settings. The account audit trail retains project IDs and action summaries.

**Log analysis** groups failed events by issue category or HTTP status and displays a five-minute peak error window per source. Select a reading to check the event. The browser uses simple phrase matching on raw log lines or structured message, msg, error and exception fields. It sends only recognized categories alongside mapped measurements. Ambiguous messages may be misclassified. Warnings are counted separately unless their HTTP status indicates failure. Undated failures appear in counts only.

**Measurement history** shows a single source and metric at a time. The overview averages include all sources. The period filter uses the last hour, six hours, day or week ending at that series’ newest observation. A snapshot can be historical. No missing values are filled. Open **Readings** to filter event levels and review errors. A visible dashboard requests only new readings after the initial load and always refreshes incident state.

Open **Settings** to change retention to 1,000, 5,000 or 10,000 readings per project. Choosing a lower limit requires confirmation and immediately removes excess readings and reviews in arrival order. An authenticated owner can POST `{"readings":5000,"confirm":true}` to `/api/projects/{id}/retention`. Raising the limit cannot restore deleted readings. The default remains 10,000.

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

The collector measures CPU and total network traffic over a one-second sample at each interval. Rates are aggregate bytes per second across interfaces, including local and virtual traffic. Rates can miss traffic between samples. Counter resets or unavailable counters leave the affected measurement blank. Memory is the current percentage used. Disk usage covers the root filesystem or current drive by default. Supply `--volume /var` or another directory to measure its filesystem. The collector sends only the measurements, time and event ID. It skips filenames, packet contents, hostnames and IP addresses.

Import the resulting file through the browser. Output files must have a new filename. Sampling runs on the machine that launches the collector and uses some resources there.

## Continuous reporting

The Codex private preview requires browser authentication and is unsuitable for unattended agents. Deploy to a stable HTTPS origin accessible to the sender. Create the project and key on that same installation. The key is shown once. Keep it out of source, browser code, logs and command history. Set SENTINEL_KEY via a secret manager. Set SENTINEL_INGEST to the full HTTPS address ending in /api/ingest. Run the collector with `python sentinel_collector.py http --push --count 0 --interval 60` or replace http with host. Stop with Ctrl+C. The host and HTTP collector retries transient network failures, HTTP 408, 429 and common temporary server errors with the same event ID. Finite jobs attempt each delivery up to three times. Continuous mode retries with delays of 2 to 60 seconds. While retrying, it holds one reading in memory and pauses sampling. Without the optional outbox, relaunching loses any undelivered sample. Invalid keys and unexpected responses stop the process. Use a process supervisor for unattended operation and monitor the last observation time. The separate provider connector has its own delivery behavior.

For custom integrations send a JSON POST to /api/ingest with Authorization set to Bearer followed by a space and the project key. Requests are limited to 4 KiB. Use one stable event_id per measurement, reusing it for retries only. Omit timestamp to use server receipt time, or supply Unix seconds. Supply at least one measurement.

| Field | Accepted value |
|---|---|
| event_id | Required string of 1 to 96 characters |
| timestamp | Nonnegative integer, at most five minutes ahead |
| status | HTTP status 100 through 599 |
| latency_ms | Nonnegative number through 86,400,000 |
| cpu_pct, memory_pct, disk_pct, db_pct | Percentages from 0 through 100 |
| net_rx_bytes_s, net_tx_bytes_s | Incoming and outgoing bytes per second, from 0 through 10^15 |
| level | ok, info, warning, error or critical |
| category | Optional timeout, access, capacity, database, connection, availability or exception label alongside a measurement |
| value | Custom number from -10^15 to 10^15 |

The API returns accepted and duplicate counts. Keys can only write to one project. Replace or revoke a key from Connect to stop its future use. New users are Members. Members, Analysts and Administrators can manage their own projects. Viewer accounts remain read-only. The separate demo is the only place that accepts simulations.

## Before production

Use separate application and migration credentials, operator-controlled signup, rate limits and quotas at the ingress, centralized secret management, TLS, backups with a restore test, monitoring, and a review of session handling. The current implementation is a single-owner pilot without team sharing, enterprise single sign-on, automatic remediation, alert delivery or a hosted uptime guarantee.


## Optional recovery after a collector restart

Download `sentinel_outbox.py` from Connect beside the updated `sentinel_collector.py` or `sentinel_connect.py`. Choose a private directory on the monitored machine and use a different SQLite file for every source and collector process. With the push environment configured, append `--outbox pending.db` to a push command. For example, use `python sentinel_collector.py host --push --count 0 --outbox host.db`.

The collector persists one unsent payload before delivery. It pauses collection until acknowledgment. On restart it replays that payload first with the original event IDs. A recovered sample counts toward a finite push. A one-shot provider push ends after successful replay. Server deduplication applies while those IDs remain in retention. The queue cannot reconstruct missed samples.

The file holds measurements and may include provider resource names. It binds a pending delivery to the original source, URL and key without storing the key itself. After changing destination or rotating a key, keep the old file private and use a separate new file. Use encrypted storage and limit access to the collector account. Without the flag the original memory-only behavior remains.
