"""Preflight and serialize MySQL upgrades for deploy/release.sh."""

import io
import re
from argparse import ArgumentParser
from contextlib import contextmanager

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from . import runtime
from .database import ROOT, engine


def configuration():
    cfg = Config(str(ROOT / "alembic.ini"), stdout=io.StringIO())
    cfg.set_main_option("script_location", str(ROOT / "backend/migrations"))
    return cfg


def plan(conn):
    server, name = conn.exec_driver_sql("SELECT @@server_uuid, DATABASE()").one()
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,60}", name):
        raise RuntimeError("Unsupported database name.")
    tables = set(inspect(conn).get_table_names())
    revision = "empty"
    if tables:
        if "alembic_version" not in tables:
            raise RuntimeError("Unversioned database. Check the target manually.")
        versions = (
            conn.exec_driver_sql("SELECT version_num FROM alembic_version")
            .scalars()
            .all()
        )
        known = {
            r.revision
            for r in ScriptDirectory.from_config(configuration()).walk_revisions()
        }
        if len(versions) != 1 or versions[0] not in known:
            raise RuntimeError("Unknown, missing or conflicting database revision.")
        revision = versions[0]
    return f"{server} {name} {revision} {runtime.schema_head()}"


@contextmanager
def locked(conn):
    # MySQL named locks belong to the session, surviving implicit DDL commits.
    key = "sentinel:" + conn.engine.url.database[:54]
    params = {"key": key}
    if conn.scalar(text("SELECT GET_LOCK(:key, 0)"), params) != 1:
        raise RuntimeError("Another migration is running.")
    try:
        yield
    finally:
        if not conn.invalidated:
            conn.rollback()
            conn.execute(text("SELECT RELEASE_LOCK(:key)"), params)


def apply(conn, expected):
    with locked(conn):
        if plan(conn) != expected:
            raise RuntimeError("Database changed since preflight.")
        conn.commit()
        cfg = configuration()
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        command.check(cfg)
        if not runtime.current(conn):
            raise RuntimeError("Upgrade did not reach the expected revision.")


def main():
    parser = ArgumentParser()
    parser.add_argument("operation", choices=["plan", "apply"])
    parser.add_argument("--expected")
    args = parser.parse_args()
    runtime.validate_settings(engine.url)
    with engine.connect() as conn:
        if args.operation == "plan":
            print(plan(conn))
        else:
            apply(conn, args.expected)


if __name__ == "__main__":
    main()
