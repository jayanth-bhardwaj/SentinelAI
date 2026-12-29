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
                patch.delenv("DATABASE_URL_FILE", raising=False)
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
                    from backend import runtime

                    with Session(engine) as db:
                        assert not runtime.current(db)
                    cfg = Config("alembic.ini")
                    command.upgrade(cfg, "head")
                    command.check(cfg)
                    command.downgrade(cfg, "base")
                    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
                    from backend import release

                    # Test the production runner from the previous installed revision.
                    command.upgrade(cfg, "cc71da6e3a09")
                    with Session(engine) as db:
                        from fastapi import HTTPException

                        from backend.main import ready

                        with pytest.raises(HTTPException, match="schema") as failure:
                            ready(db)
                        assert failure.value.status_code == 503
                    with engine.connect() as conn:
                        expected = release.plan(conn)
                        assert " cc71da6e3a09 " in expected
                        release.apply(conn, expected)
                        with pytest.raises(RuntimeError, match="changed"):
                            release.apply(conn, expected)
                        release.apply(conn, release.plan(conn))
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


def test_model_fit_releases_project_for_new_readings(mysql_engine, monkeypatch):
    from backend import learning, projects
    from backend.database import Project, User

    with Session(mysql_engine, expire_on_commit=False) as trainer:
        user = User(username="training-lock", role="Member")
        trainer.add(user)
        trainer.flush()
        p = Project(
            owner_id=user.id,
            name="Online",
            kind="server",
            created_at=1700000000,
            metric_name="Value",
        )
        trainer.add(p)
        trainer.flush()
        rows = [
            projects.Reading(timestamp=1700000000 + i, cpu_pct=25) for i in range(40)
        ]
        projects.save_readings(trainer, p, rows, "file")
        trainer.commit()
        fit = learning.fit_version

        def ingest_while_training(*args):
            assert not trainer.in_transaction()
            with Session(mysql_engine) as writer:
                current = writer.get(Project, p.id, with_for_update={"nowait": True})
                assert current.training_claim
                projects.save_readings(
                    writer,
                    current,
                    [projects.Reading(timestamp=1700000040, cpu_pct=28)],
                    "file",
                )
                writer.commit()
            return fit(*args)

        monkeypatch.setattr(learning, "fit_version", ingest_while_training)
        locked = projects.owned(trainer, user, p.id, True)
        assert learning.train(trainer, locked, manual=True) == 1
        current = trainer.get(Project, p.id)
        assert current.training_due and current.training_claim is None


def test_project_invitation_lifecycle(mysql_engine):
    from backend import access, projects
    from backend.database import ProjectAccess, User

    with Session(mysql_engine, expire_on_commit=False) as db:
        owner = User(username="share-owner", role="Member")
        guest = User(username="share-viewer", role="Viewer")
        db.add_all([owner, guest])
        db.commit()
        p = projects.create(
            db, owner, projects.NewProject(name="Shared host", kind="server")
        )
        pid = p["id"]
        access.share(
            db, owner, pid, access.Share(action="invite", username=guest.username)
        )
        assert access.invitations(db, guest)[0]["owner"] == owner.username
        assert not projects.list_projects(db, guest)
        access.reply(db, guest, pid, access.Reply(action="accept"))
        assert projects.history(db, guest, pid)["project"]["shared"]
        assert access.members(db, owner, pid)[0]["accepted"]
        projects.remove(db, owner, pid)
        assert db.get(ProjectAccess, (pid, guest.id)) is None
        assert not projects.list_projects(db, guest)


def test_migration_exclusion_and_database_guards(mysql_engine):
    from backend import release

    with mysql_engine.connect() as a, mysql_engine.connect() as b:
        with release.locked(a), pytest.raises(RuntimeError, match="running"):
            release.apply(b, release.plan(b))
        with release.locked(b):
            pass
        a.exec_driver_sql("UPDATE alembic_version SET version_num='unknown'")
        with pytest.raises(RuntimeError, match="Unknown"):
            release.plan(a)
        a.rollback()
