# SentinelAI architecture

SentinelAI runs as one FastAPI application serving a React and TypeScript dashboard, a JSON API and background jobs for scheduled HTTPS checks and model training. The [background services](deployment.md) can also run in a separate process. SQLAlchemy stores project data in MySQL. Alembic manages schema changes.

```mermaid
flowchart TD
    UI["React dashboard"] -->|Signed-in requests| API["FastAPI access checks"]
    File["CSV, JSON or logs"] -->|Local parsing and column selection| UI
    API -->|Historical imports| Store[(MySQL)]
    API -->|Manage sites and schedules| Checks["HTTPS workers"]
    Checks --> Live["Live measurements"]
    Host["Host or HTTP collector"] --> Ingest["Project key and input validation"]
    Connect["GitHub Actions, Docker, AWS, Azure, MySQL or PostgreSQL connector"] --> Ingest
    Ingest --> Live
    Live --> Store
    Live -->|Fresh samples| Rules["Incident rules"]
    Rules -->|Breaches and recovery| Store
    Store -->|Due project and review labels| Fit["Chronological validation and refit"]
    Fit -->|Last three versions per stream| Store
    Store -->|Dated history and saved models| ML["On-demand anomaly scoring"]
    Store -->|Readings and incident evidence| Help["Read-only Copilot"]
    Store --> Trends["Drift and capacity trends"]
    Trends --> View
    ML --> Help
    Model["Optional server-side Qwen"] -->|Topic or suggested check| Help
    Store --> View["Project API responses"]
    Help --> View
    ML --> View
    View --> UI
```

## Data and access

- Registered users can read their own projects and those explicitly [shared with them](access.md). Project writes require ownership and an eligible role. A project key grants ingestion only. Rotate or revoke keys in **Connect**.
- Sign-in uses an eight-hour session. An opaque HttpOnly cookie is the default. Hosted previews can use a per-tab token when cookies are restricted. The API stores the session digest. Keep the frontend on the same origin and use TLS with secure cookies.
- Uploaded monitoring files are parsed in the browser. The API stores mapped measurements and approved outcome labels. Raw log lines and original files stay off the server. A project name can be derived from the filename, so review it before saving.
- The collector measures the computer where it runs. Each project key represents one API stream. Use one project per monitored host or service. The cloud preview requires browser authentication. Use snapshot import there.
- Website workers claim a due slot, perform the check outside the database transaction and recheck the claim before storing it. Scheduled checking needs an awake server. Host reporting also needs a running collector and a reachable ingest endpoint.
- Live ingestion and the resulting incident updates share a transaction. A project lock serializes writes. MySQL connections use READ COMMITTED so a request waiting for that lock sees the preceding writer’s committed readings and model versions. Reusing an event ID while its observation is retained suppresses duplicate samples. Historical imports do not trigger incident alerts.
- The simulator is disabled by default. Local development requires an explicit server setting and a separate demo session. Simulation data never enters registered projects.

## Storage and refresh

The newest 1,000 observations by arrival ID form the dashboard and analysis window. The initial authenticated project GET loads this window. Later requests include `?after=<latest-reading-id>`. Responses include up to 1,000 newer rows in descending ID order, current rules, notifications, incident state and server time. An idle refresh has an empty readings array. The browser keeps a bounded list and discards it when switching projects. An inactive tab pauses ordinary polling unless desktop alerts are enabled. Automatic refresh skips a tick while an earlier request is pending. Failures increase the polling delay up to one minute. A successful response restores the ten-second interval.

Project retention defaults to 10,000 observations. Owners can choose 1,000, 5,000 or 10,000. Lowering the limit deletes older observations and their anomaly reviews on confirmation and clears saved models. New versions can be trained on retained data. Normal rolling expiry removes observations while independently retained model versions can still reflect their aggregate behavior. Incident evidence and account audit history are independent. Readings outside the dashboard window can remain stored without appearing in charts.

## Decisions and limits

Threshold rules generate incidents. Two subsequent healthy measurements of the same signal and source verify recovery. Anomaly scoring runs on demand using earlier readings and does not create incidents. Copilot can suggest checks and link to observations. It cannot execute changes. The optional server-side model only selects an approved topic or step.

The private preview can sleep. It is unsuitable for unattended production alerts. [Monitoring setup](monitoring.md) covers the collector, host permissions and ingest fields. [Analytics and Copilot](intelligence.md) covers scoring, evaluation and model limits.
