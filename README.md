# SentinelAI
Intelligent Cloud Operations & Security Platform

## First working build

Explore synthetic health and traffic for six services. A private demo starts automatically on first visit. Pick **Run simulation → Payment API → High API traffic → Start simulation**. Watch service health drop to 83%. Stop the scenario, confirm, then open **Simulations** for the before and after readings. **Audit log** shows the sequence of actions.

The simulator calculates measurements in Python. It never generates real traffic or inspects the host. The chart reconstructs sample history from timestamps and the latest 100 runs. MySQL saves identity, session digests, run boundaries, initial and recovery evidence, and audit entries. Continuous telemetry ingestion, incident correlation, machine learning, AI investigation and AWS deployment remain future work.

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

On Linux use `python3 -m venv .venv` then `source .venv/bin/activate` for the first two commands. Visit http://localhost:8100. For hot reload, run `npm --prefix frontend run dev` in another terminal and use Vite's local URL. The API stays on port 8100. For HTTPS set COOKIE_SECURE=true before starting the API. Use the private development preview only for synthetic data.

## Accounts

Open `/?signin=1` to skip the automatic demo, or use the account menu to leave the session-only demo and register. Usernames accept 3–32 ASCII letters, digits, underscores, dots or hyphens. Passwords require 12–128 characters. A new account has Viewer access. A trusted workspace owner can grant persistent simulation rights with `python -m backend.role USERNAME Analyst`. Reload the dashboard after a role change. No default credentials are provided.

## Verification

- `python -m pytest -q backend/tests` uses isolated SQLite databases and synthetic scenarios.
- `python -m alembic check` compares MySQL with the current models.
- `npm --prefix frontend run build` type-checks and bundles the console.
- Run the browser smoke test against a disposable development instance. Install Playwright with `python -m pip install playwright` and `python -m playwright install chromium`. Then run `python frontend/tests/smoke.py`. It creates test records and checks the desktop and mobile flows. SENTINEL_TEST_URL overrides the default localhost URL.

- Run `python frontend/tests/embedded.py` against the same development instance for the cross-site iframe regression test. This uses a loopback parent page and checks sign-in, an interrupted first request, polling, reload and logout.

## Project documents

[Requirements and milestones](docs/requirements.md) · [Architecture and access model](docs/architecture.md) · [Console design](docs/console.md)
