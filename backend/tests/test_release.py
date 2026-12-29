"""Production guards without requiring production credentials."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend import main, role, runtime
from backend.database import ROOT, WorkerHeartbeat
from backend.tests.test_api import engine as engine  # noqa: PLC0414


def test_release_identity():
    version = runtime.VERSION
    assert main.app.version == version
    assert TestClient(main.app).get("/api/version").json() == {"version": version}
    for name in ("package.json", "package-lock.json"):
        assert json.loads((ROOT / "frontend" / name).read_text())["version"] == version


def test_production_settings(monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("SENTINEL_WORKERS", "external")
    monkeypatch.setenv("SENTINEL_REGISTRATION", "closed")
    monkeypatch.setenv("SENTINEL_DEMO", "false")
    monkeypatch.setenv("DATABASE_URL_FILE", "/run/secrets/mysql")
    url = make_url(
        "mysql+pymysql://test:test@mysql/test?ssl_ca=/ca&ssl_check_hostname=true"
    )
    runtime.validate_settings(url)
    for key, value in (
        ("COOKIE_SECURE", "false"),
        ("SENTINEL_WORKERS", "inline"),
        ("SENTINEL_DEMO", "true"),
        ("SENTINEL_REGISTRATION", ""),
        ("DATABASE_URL_FILE", ""),
    ):
        with monkeypatch.context() as patch:
            patch.setenv(key, value)
            with pytest.raises(RuntimeError):
                runtime.validate_settings(url)
    for unsafe in (
        make_url("sqlite://"),
        url.set(query={}),
        url.update_query_dict({"ssl_disabled": "true"}),
    ):
        with pytest.raises(RuntimeError):
            runtime.validate_settings(unsafe)


def test_idle_worker_and_schema_readiness(engine, monkeypatch):
    monkeypatch.setattr(runtime, "PRODUCTION", True)
    monkeypatch.setattr(runtime, "engine", engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        conn.execute(
            text("INSERT INTO alembic_version VALUES (:rev)"),
            {"rev": runtime.schema_head()},
        )
    client = TestClient(main.app)
    assert client.get("/api/ready").status_code == 503
    runtime.pulse()
    assert client.get("/api/ready").status_code == 200
    with Session(engine) as db:
        row = db.get(WorkerHeartbeat, 1)
        row.build = "older"
        db.commit()
        assert client.get("/api/ready").status_code == 503
        row.build = runtime.BUILD
        row.last_seen = int(time.time()) - 61
        db.commit()
        assert client.get("/api/ready").status_code == 503
    runtime.pulse()
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num='older'"))
    assert client.get("/api/ready").status_code == 503
    assert client.get("/api/health").status_code == 200


def test_private_provisioning(engine):
    from secrets import token_urlsafe

    from sqlalchemy.exc import IntegrityError

    with Session(engine) as db:
        password = token_urlsafe(20)
        with pytest.raises(ValueError):
            role.provision(db, "bad", "Administrator", "short")
        user = role.provision(db, "Operator", "Administrator", password)
        assert user.username == "operator" and user.role == "Administrator"
        assert main.hasher.verify(user.password_hash, password)
        db.commit()
        with pytest.raises(IntegrityError):
            role.provision(db, "operator", "Member", password)


def test_diagnostics_report_schema_without_reading_project_data(engine, monkeypatch):
    from backend import doctor, maintenance

    monkeypatch.setattr(runtime, "PRODUCTION", False)
    with Session(engine) as db:
        checks = doctor.database_checks(db, runtime, maintenance)
        assert checks == {"database": "ok", "schema": "missing migration history"}
        db.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        db.execute(text("INSERT INTO alembic_version VALUES ('older')"))
        checks = doctor.database_checks(db, runtime, maintenance)
        assert checks == {"database": "ok", "schema": "revision mismatch"}
        db.execute(
            text("UPDATE alembic_version SET version_num=:rev"),
            {"rev": runtime.schema_head()},
        )
        assert doctor.database_checks(db, runtime, maintenance)["deadlines"] == "ok"
        monkeypatch.setattr(runtime, "PRODUCTION", True)
        assert "missing" in doctor.database_checks(db, runtime, maintenance)["worker"]


def test_doctor_rejects_stale_build_and_collectors(tmp_path, monkeypatch):
    from backend import doctor

    monkeypatch.delenv("SENTINEL_REVISION", raising=False)
    dist = tmp_path / "frontend/dist"
    public = tmp_path / "frontend/public"
    (dist / "assets").mkdir(parents=True)
    public.mkdir()
    (tmp_path / "VERSION").write_text("1.0")
    (dist / "sentinel-build.json").write_text('{"version":"1.0","revision":"local"}')
    (dist / "index.html").write_text('<script src="/assets/main.js"></script>')
    assert doctor.console_status(tmp_path) == "missing console assets"
    (dist / "assets/main.js").write_text("console.log(1)")
    for name in ("collector", "connect", "stream", "outbox"):
        for folder in [public, dist]:
            (folder / f"sentinel_{name}.py").write_text("ok")
    assert doctor.console_status(tmp_path) == "ok"
    (public / "sentinel_connect.py").write_text("new")
    assert doctor.console_status(tmp_path) == "collector mismatch"
    monkeypatch.setenv("SENTINEL_REVISION", "different")
    assert doctor.console_status(tmp_path) == "release mismatch"
