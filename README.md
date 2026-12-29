# SentinelAI
Intelligent Cloud Operations & Security Platform

[Discover a repository, connect a private staging store and verify delivery](docs/private-staging.md)

[Production setup, release checks and rollback](docs/production.md) · [Release notes](CHANGELOG.md)

[Private platform monitoring](docs/platform-monitoring.md) · [Real Project 1 system design](docs/real-project-1.md) · [Project 1 PDF](docs/Real-Project-1.pdf)

## Monitor your own work

Open [Reports](docs/reporting.md) to review a service’s availability, resource trends and incident history. Manage teams, failed deliveries and device sessions under [Security Center](docs/access.md). Existing installations should follow the [upgrade guide](docs/operations.md#upgrade-and-deployment) before starting this release.

Use **Dashboard** for cross-project health, security cases and connector management. Open a project and select **Operations → Services** to add services, map dependencies and monitor them together. The original project keeps its key and history. The [Operations guide](docs/operations.md) covers structured events, traces, incident response, external notifications and application security. For an existing installation, follow the upgrade steps in the guide before starting this version.

Create an account and type a task to see suggestions as you go. Enter an authorized public HTTPS address to verify it, record the first check and open a dashboard that updates automatically. SentinelAI suggests suitable measurements, inspects supported files locally and explains how to supply missing data. Save approved readings to a private project, review measurements and errors, or connect a reporting service using a project-specific ingest key.

Open a project's **Incidents** tab to adjust alert thresholds. The **Alert inbox** brings live failures, slow responses and resource alerts together. Review the readings, acknowledge the issue and follow recovery across checks.

Use **Connect** to collect GitHub Actions results, AWS EC2 and RDS CPU, Azure VM CPU, MySQL and PostgreSQL connection usage and latency, or Docker health and resource data. Public GitHub runs can be imported in the browser. Other sources use a downloadable Python connector and a local provider CLI or database driver. **Security Center** shows sign-in activity, other active sessions and project keys.

For server monitoring, type **disk** or **server**, select the server suggestion and create a project. Open **Connect** to download the collector. It measures CPU, memory, disk usage and network rates. You can import a CSV first and enable continuous reporting on a reachable installation.

[System diagram and architecture](docs/architecture.md) · [Monitoring guide and API contract](docs/monitoring.md) · [Background services](docs/deployment.md)

Website checks run every minute while the server is awake. The private preview can sleep. File imports also work in the preview. External agents require a reachable installation. The simulator is disabled by default.

Use **ML Analytics** to review unusual changes after 24 earlier dated measurements per source and metric. At 40 dated readings, eligible streams get a saved model with chronological validation. Review findings, compare versions and check for drift and capacity trends. **AI Copilot** investigates project readings and incident evidence. The optional local language model helps interpret questions and select next checks. See [installation, model limits and evaluation](docs/intelligence.md).

## Run on a development machine

Use Python 3.12, Node 24 with npm and Docker Compose v2. Commands below start in the repository root in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
# First setup only. Keep the same password for the existing MySQL volume.
python -c "from pathlib import Path; import secrets; Path('.env').open('x').write(Path('.env.example').read_text().replace('MYSQL_PASSWORD=', 'MYSQL_PASSWORD='+secrets.token_hex(32)))"
docker compose up -d --wait
python -m alembic upgrade head
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn backend.main:app --port 8100
```

On Linux use `python3 -m venv .venv` then `source .venv/bin/activate` for the first two commands. Visit http://localhost:8100. For hot reload, run `npm --prefix frontend run dev` in another terminal and use Vite's local URL. The API stays on port 8100. For HTTPS set COOKIE_SECURE=true before starting the API. Use non-sensitive data in development.

## Accounts

Sign-in is the default. Usernames accept 3–32 ASCII letters, digits, underscores, dots or hyphens. Passwords require 12–128 characters. Existing Viewer accounts remain read-only. An operator with database access can grant project creation rights with `python -m backend.role USERNAME Member`. New accounts are Members. They can accept read-only invitations to other projects. No default credentials are provided.

[Accounts, teams and access controls](docs/access.md) · [MySQL backup and recovery](docs/recovery.md)

## Verification

Run `python -m backend.doctor` from the configured application environment after building the console and migrating the database. It performs read-only checks and exits with a nonzero code on failure. See [diagnostics](docs/production.md#diagnose-a-private-installation) and [real-project testing](docs/real-project-testing.md).

Install the development dependencies with `python -m pip install -r backend/requirements-dev.txt`. The base requirements exclude test and lint tools. Browser tests also require Playwright, Chromium and psutil. Use a disposable instance with a separate database for browser tests.

For simulator regression tests only, set `SENTINEL_DEMO=true` on the development API, restart it and visit `/?demo=1`. Regular sign-in stays separate. Keep this setting disabled on shared deployments.

- `python -m pytest -q backend/tests` uses isolated SQLite databases and synthetic scenarios. To include the MySQL regression test, set `SENTINEL_TEST_MYSQL_URL` to a SQLAlchemy URL for a disposable MySQL 8 server with database creation and removal privileges. The test creates a random schema, verifies a full upgrade, rollback and re-upgrade, checks overlapping imports and training requests, then removes that test schema. Without this variable, pytest skips the MySQL test.
- `python -m alembic check` compares MySQL with the current models.
- `npm --prefix frontend run build` type-checks and bundles the console.
- Run the browser smoke test against a disposable development instance. Install Playwright with `python -m pip install playwright psutil` and `python -m playwright install chromium`. Then run `python frontend/tests/smoke.py`. It creates test records and checks the desktop and mobile flows. SENTINEL_TEST_URL overrides the default localhost URL.

- Run `python frontend/tests/embedded.py` against the same development instance for the cross-site iframe regression test. This uses a loopback parent page and checks sign-in, an interrupted first request, polling, reload and logout.

- Run `python frontend/tests/projects.py` to check project setup, collection of real HTTP measurements from the local test server, mapping, import, duplicate handling, ingest keys and project deletion.

- Run `python frontend/tests/incidents.py` on a disposable development instance to verify the live ingest and recovery flow. The test substitutes the desktop notification API so no system popups are sent.

- Run `python frontend/tests/learning.py` to check database reports, training, model history, drift, capacity projections and log privacy.
- Run `python frontend/tests/access.py` on a disposable development instance to check sharing, revocation, password changes and sign-in.
- Run `python frontend/tests/stability.py` against the disposable development instance to verify slow polling, stale data warnings, retry timing and reconnection.
- Run `python frontend/tests/monitoring.py` to check host samples, incremental refresh, network history, rules, retention and log filters.

- Run `python frontend/tests/connectors.py` on a disposable development instance to test connector setup, report validation and session revocation. It uses fixture data by default. `LIVE_PUBLIC_GITHUB=1` exercises the GitHub API in the browser.

- Run `python -m backend.evaluate` for the labelled anomaly benchmark. Run `python frontend/tests/intelligence.py` against a disposable development instance. Set `CHECK_LLM=1` to require the local language model in the browser test.

## Earlier prototype

[Simulation requirements](docs/archive/simulation-requirements.md) · [Simulation architecture](docs/archive/simulation-architecture.md) · [Simulation console](docs/archive/simulation-console.md)
