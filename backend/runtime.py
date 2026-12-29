"""Release identity and production-only startup and readiness checks."""

import asyncio
import os
import time
from functools import cache

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from .database import ROOT, WorkerHeartbeat, engine

VERSION = (ROOT / "VERSION").read_text().strip()
BUILD = VERSION + "+" + os.getenv("SENTINEL_REVISION", "local")
PRODUCTION = os.getenv("SENTINEL_ENV") == "production"


@cache
def schema_head():
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend/migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def validate_settings(url):
    if (
        os.getenv("COOKIE_SECURE", "true").lower() != "true"
        or os.getenv("SENTINEL_DEMO", "false").lower() != "false"
        or os.getenv("SENTINEL_WORKERS") != "external"
        or os.getenv("SENTINEL_REGISTRATION") not in ("closed", "open")
    ):
        raise RuntimeError("Check production cookies, demo, workers and registration.")
    if (
        not os.getenv("DATABASE_URL_FILE")
        or url.drivername != "mysql+pymysql"
        or not url.host
        or not url.database
        or not url.username
        or not url.password
        or not url.query.get("ssl_ca")
        or url.query.get("ssl_check_hostname") != "true"
        or set(url.query) - {"ssl_ca", "ssl_check_hostname", "charset"}
    ):
        raise RuntimeError("Use a private MySQL URL file with verified TLS.")


def current(db):
    try:
        versions = (
            db.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        )
    except ProgrammingError as exc:
        # MySQL ER_NO_SUCH_TABLE on a new, unversioned database.
        if exc.orig.args and exc.orig.args[0] == 1146:
            return False
        raise
    return versions == [schema_head()]


def startup():
    if PRODUCTION:
        validate_settings(engine.url)
        with Session(engine) as db:
            if not current(db):
                raise RuntimeError("Apply the release migrations before starting.")


def pulse():
    with Session(engine) as db:
        db.merge(WorkerHeartbeat(id=1, build=BUILD, last_seen=int(time.time())))
        db.commit()


async def heartbeat():
    while True:
        await asyncio.to_thread(pulse)
        await asyncio.sleep(15)


def worker_ready(db, now):
    if not current(db):
        return False
    row = db.get(WorkerHeartbeat, 1)
    return row is not None and row.build == BUILD and 0 <= now - row.last_seen <= 60
