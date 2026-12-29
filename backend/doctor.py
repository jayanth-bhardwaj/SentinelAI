"""Read-only operator diagnostics. Never emit URLs, credentials or row contents."""

import json
import os
import re
import time
from importlib import import_module
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def console_status(root):
    dist = root / "frontend/dist"
    try:
        expected = {
            "version": (root / "VERSION").read_text().strip(),
            "revision": os.getenv("SENTINEL_REVISION", "local"),
        }
        if json.loads((dist / "sentinel-build.json").read_text()) != expected:
            return "release mismatch"
        paths = re.findall(
            r'"(/assets/[a-zA-Z0-9_.-]+)"', (dist / "index.html").read_text()
        )
        if not any(p.endswith(".js") for p in paths) or not all(
            (dist / p[1:]).is_file() for p in paths
        ):
            return "missing console assets"
        for name in (
            "sentinel_collector",
            "sentinel_connect",
            "sentinel_stream",
            "sentinel_outbox",
        ):
            source = root / "frontend/public" / (name + ".py")
            if source.read_bytes() != (dist / source.name).read_bytes():
                return "collector mismatch"
    except (OSError, ValueError):
        return "missing or invalid console build"
    return "ok"


def database_checks(db, runtime, maintenance):
    checks = {}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
        if not inspect(db.connection()).has_table("alembic_version"):
            checks["schema"] = "missing migration history"
            return checks
        if not runtime.current(db):
            checks["schema"] = "revision mismatch"
            return checks
        checks["schema"] = "ok"
        now = int(time.time())
        if runtime.PRODUCTION:
            checks["worker"] = (
                "ok"
                if runtime.worker_ready(db, now)
                else "missing, stale or different build"
            )
        checks["deadlines"] = "overdue" if maintenance.overdue(db, now) else "ok"
    except SQLAlchemyError:
        checks["database"] = "connection or query failed"
    return checks


def diagnose():
    checks = {"console": console_status(ROOT)}
    for module in ("reportlab.pdfgen.canvas", "PIL.Image", "sklearn"):
        try:
            import_module(module)
            checks[module] = "ok"
        except (ImportError, OSError, ValueError):
            checks[module] = "dependency unavailable"
    try:
        from . import maintenance, runtime

        if runtime.PRODUCTION:
            runtime.validate_settings(runtime.engine.url)
        with Session(runtime.engine) as db:
            checks.update(database_checks(db, runtime, maintenance))
    except (RuntimeError, ValueError, ImportError, OSError, SQLAlchemyError):
        checks["configuration"] = "check settings, database driver and private files"
    return checks


if __name__ == "__main__":
    result = diagnose()
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(int(any(value != "ok" for value in result.values())))
