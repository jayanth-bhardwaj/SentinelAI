# SentinelAI
Intelligent Cloud Operations & Security Platform

## Monitor your own work

Create an account and type a task to see suggestions as you go. Enter an authorized public HTTPS address to verify it, record the first check and open a dashboard that updates automatically. SentinelAI suggests suitable measurements, inspects supported files locally and explains how to supply missing data. Save approved readings to a private project, review measurements and errors, or connect a reporting service using a project-specific ingest key.

Open a project's **Incidents** tab to adjust alert thresholds. The **Alert inbox** brings live failures, slow responses and resource alerts together. Review the readings, acknowledge the issue and follow recovery across checks.

Use **Connect** to collect GitHub Actions results, AWS EC2 CPU samples or Docker health and resource data. Public GitHub runs can be imported in the browser. Other sources use a downloadable Python connector and the local provider CLI. **Security Center** shows sign-in activity, other active sessions and project keys.

[Monitoring guide and API contract](docs/monitoring.md)

Website checks run every minute while the server is awake. The private preview can sleep. File imports also work in the preview. External agents require a reachable installation. **Explore demo workspace** opens a separate synthetic lab. Demo data cannot enter a registered project.

Use **ML Analytics** to review unusual changes after 24 earlier dated measurements per source and metric. **AI Copilot** investigates project readings and incident evidence. The optional local language model helps interpret questions and select next checks. See [installation, model limits and evaluation](docs/intelligence.md).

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

Sign-in is the default. Usernames accept 3–32 ASCII letters, digits, underscores, dots or hyphens. Passwords require 12–128 characters. Existing Viewer accounts remain read-only. An operator with database access can grant project creation rights with `python -m backend.role USERNAME Member`. New accounts are Members with access only to their own projects. No default credentials are provided.

## Verification

- `python -m pytest -q backend/tests` uses isolated SQLite databases and synthetic scenarios.
- `python -m alembic check` compares MySQL with the current models.
- `npm --prefix frontend run build` type-checks and bundles the console.
- Run the browser smoke test against a disposable development instance. Install Playwright with `python -m pip install playwright` and `python -m playwright install chromium`. Then run `python frontend/tests/smoke.py`. It creates test records and checks the desktop and mobile flows. SENTINEL_TEST_URL overrides the default localhost URL.

- Run `python frontend/tests/embedded.py` against the same development instance for the cross-site iframe regression test. This uses a loopback parent page and checks sign-in, an interrupted first request, polling, reload and logout.

- Run `python frontend/tests/projects.py` to check project setup, collection of real HTTP measurements from the local test server, mapping, import, duplicate handling, ingest keys and project deletion.

- Run `python frontend/tests/incidents.py` on a disposable development instance to verify the live ingest and recovery flow. The test substitutes the desktop notification API so no system popups are sent.

- Run `python frontend/tests/connectors.py` on a disposable development instance to test connector setup, report validation and session revocation. It uses fixture data by default. `LIVE_PUBLIC_GITHUB=1` exercises the GitHub API in the browser.

- Run `python -m backend.evaluate` for the labelled anomaly benchmark. Run `python frontend/tests/intelligence.py` against a disposable development instance. Set `CHECK_LLM=1` to require the local language model in the browser test.

## Project documents

Earlier simulation milestone documents follow. The monitoring guide supersedes the original default demo and account model.

[Requirements and milestones](docs/requirements.md) · [Architecture and access model](docs/architecture.md) · [Console design](docs/console.md)
