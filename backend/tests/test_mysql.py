"""Opt-in checks on an isolated MySQL server, using a new database per run."""

import os
from secrets import token_hex

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session


@pytest.fixture(scope="module")
def mysql_engine():
    target = os.getenv("SENTINEL_TEST_MYSQL_URL")
    if not target:
        pytest.skip("Set SENTINEL_TEST_MYSQL_URL to a disposable MySQL server")
    url = make_url(target)
    if url.get_backend_name() != "mysql":
        pytest.fail("The integration suite requires MySQL")

    # Never run migrations on the supplied database. Create a fresh schema.
    name = "sentinel_test_" + token_hex(12)
    admin = create_engine(url.set(database=""), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.exec_driver_sql(f"CREATE DATABASE {name}")
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv(
                    "DATABASE_URL",
                    url.set(database=name).render_as_string(hide_password=False),
                )
                from backend import database

                engine = database.connect()
                patch.setattr(database, "engine", engine)
                try:
                    with engine.connect() as conn:
                        assert (
                            conn.exec_driver_sql("SELECT DATABASE()").scalar_one()
                            == name
                        )
                    cfg = Config("alembic.ini")
                    command.upgrade(cfg, "head")
                    command.check(cfg)
                    command.downgrade(cfg, "base")
                    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
                    command.upgrade(cfg, "head")
                    command.check(cfg)
                    yield engine
                finally:
                    engine.dispose()
        finally:
            with admin.connect() as conn:
                conn.exec_driver_sql(f"DROP DATABASE {name}")
    finally:
        admin.dispose()


def test_overlapping_project_writes(mysql_engine):
    from backend import learning, projects
    from backend.database import ModelVersion, Project, User

    # Reproduce the request order deterministically. B commits between A's
    # authentication read and A acquiring the project write lock.
    with (
        Session(mysql_engine, expire_on_commit=False) as b,
        Session(mysql_engine, expire_on_commit=False) as a,
    ):
        user = User(username="integration", role="Member")
        b.add(user)
        b.flush()
        p = Project(
            owner_id=user.id,
            name="History",
            kind="server",
            metric_name="Value",
            created_at=1700000000,
        )
        b.add(p)
        b.commit()
        rows = [
            projects.Reading(timestamp=1700000000 + i, cpu_pct=22) for i in range(40)
        ]
        owner = a.scalar(select(User).filter_by(id=user.id))
        assert (
            projects.save_readings(
                b, projects.owned(b, user, p.id, True), rows, "file"
            )["accepted"]
            == 40
        )
        b.commit()
        result = projects.save_readings(
            a, projects.owned(a, owner, p.id, True), rows, "file"
        )
        assert result == {"accepted": 0, "duplicates": 40}
        a.commit()

        owner = a.scalar(select(User).filter_by(id=user.id))
        assert learning.train(b, projects.owned(b, user, p.id, True), manual=True) == 1
        assert learning.train(a, projects.owned(a, owner, p.id, True), manual=True) == 0
        assert len(a.scalars(select(ModelVersion)).all()) == 1
