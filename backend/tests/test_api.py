import os
from secrets import token_urlsafe

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["COOKIE_SECURE"] = "true"
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.database import Base, Login, User, sessions
from backend.main import COOKIE, app, attempts
from backend.simulator import sample, snapshot


@pytest.fixture()
def engine():
    db = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(db)

    def override():
        with Session(db, expire_on_commit=False) as session:
            yield session

    attempts.clear()
    app.dependency_overrides[sessions] = override
    yield db
    app.dependency_overrides.clear()
    db.dispose()


def client():
    return TestClient(app, base_url="https://testserver", headers={"X-Sentinel": "1"})


payload = {"service": "Payment API", "scenario": "High API traffic"}


def test_auth(engine):
    c = client()
    assert c.get("/api/overview").status_code == 401
    creds = {"username": "tester", "password": token_urlsafe(24)}
    response = c.post("/api/register", json=creds)
    assert response.json()["role"] == "Viewer"
    assert all(
        flag in response.headers["set-cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=lax")
    )
    token = c.cookies.get(COOKIE)
    assert c.post("/api/runs", json=payload).status_code == 403
    with Session(engine) as db:
        assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
        assert db.scalar(select(Login.digest)) != token
    c.post("/api/logout")
    assert c.get("/api/me", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401
    assert (
        c.post("/api/login", json={**creds, "password": token_urlsafe(20)}).status_code
        == 401
    )
    assert c.post("/api/login", json=creds).status_code == 200
    assert c.cookies.get(COOKIE) != token
    with Session(engine) as db:
        login = db.scalar(select(Login))
        login.expires = 1
        db.commit()
    assert c.get("/api/me").status_code == 401


def test_validation(engine):
    c = client()
    assert TestClient(app).post("/api/demo").status_code == 403
    assert (
        c.post("/api/demo", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    )
    assert c.post("/api/demo", content="a" * 5000).status_code == 413
    body = {
        "username": "someone",
        "password": token_urlsafe(16),
        "role": "Administrator",
    }
    bad = c.post("/api/register", json=body)
    assert bad.status_code == 422 and body["password"] not in bad.text
    c.post("/api/demo")
    assert (
        c.post("/api/runs", json={**payload, "service": "unknown"}).status_code == 422
    )
    assert c.get("/api/overview?minutes=100000").status_code == 422


def test_isolation_and_stop(engine):
    a, b = client(), client()
    for c in (a, b):
        assert c.post("/api/demo").status_code == 200
    run = a.post("/api/runs", json=payload)
    assert run.status_code == 201
    assert a.post("/api/runs", json=payload).status_code == 409
    path = f"/api/runs/{run.json()['id']}/stop"
    assert b.post(path).status_code == 404
    assert b.get("/api/overview").json()["runs"] == []
    active = a.get("/api/overview").json()
    assert active["services"][1]["status"] == "Degraded"
    assert active["runs"][0]["evidence"]["cpu"] == 92
    for _ in range(2):
        assert a.post(path).json()["recovery"]["status"] == "Healthy"
    final = a.get("/api/overview").json()
    assert final["services"][1]["status"] == "Healthy"
    assert len(final["events"]) == 3


def test_limits(engine):
    c = client()
    for _ in range(12):
        assert c.post("/api/login", json={}).status_code == 422
    assert c.post("/api/login", json={}).status_code == 429


@pytest.mark.parametrize(
    "fault",
    [
        "High API traffic",
        "Memory pressure",
        "CPU overload",
        "Database slowdown",
        "Service outage",
        "API errors",
    ],
)
def test_scenarios(fault):
    result = sample("Auth Service", 1000, fault)
    assert result == sample("Auth Service", 1000, fault)
    assert result["status"] == ("Offline" if fault == "Service outage" else "Degraded")
    assert sample("Auth Service", 1000)["status"] == "Healthy"


def test_timeline():
    data = snapshot(1000, [], 15)
    assert len(data["series"]) == 91
    assert data["series"][0]["at"] == 100
    assert data["series"][-1]["rps"] == sum(r["rps"] for r in data["services"])


def test_probe_prefers_http_only_session(engine):
    c = client()
    probe = c.post("/api/session-probe").json()["probe"]
    issued = c.post("/api/demo", headers={"X-Sentinel-Probe": probe})
    assert "tabToken" not in issued.json()
    assert "HttpOnly" in issued.headers["set-cookie"]
    assert c.get("/api/me").status_code == 200
    assert (
        c.get("/api/me", headers={"X-Sentinel-Session": "expired"}).status_code == 401
    )


def test_administrator_without_cookies(engine):
    creds = {"username": "preview-admin", "password": token_urlsafe(24)}
    bootstrap = client()
    assert bootstrap.post("/api/register", json=creds).status_code == 200
    bootstrap.post("/api/logout")
    with Session(engine) as db:
        db.scalar(select(User)).role = "Administrator"
        db.commit()
    c = client()
    probe = c.post("/api/session-probe").json()["probe"]
    c.cookies.clear()
    headers = {"X-Sentinel-Probe": probe}
    refused = c.post(
        "/api/login", json={**creds, "password": token_urlsafe(24)}, headers=headers
    )
    assert refused.status_code == 401 and "tabToken" not in refused.json()
    issued = c.post("/api/login", json=creds, headers=headers)
    assert "set-cookie" not in issued.headers
    assert issued.headers["cache-control"] == "no-store"
    token = issued.json()["tabToken"]
    assert c.get("/api/me").status_code == 401
    c.headers.update({"X-Sentinel-Session": token})
    profile = c.get("/api/me").json()
    assert profile["role"] == "Administrator" and "tabToken" not in profile
    assert c.get("/api/overview").status_code == 200
    assert c.post("/api/runs", json=payload).status_code == 201
    assert c.post("/api/logout").status_code == 200
    assert c.get("/api/overview").status_code == 401


def test_preview_requests_tab_even_if_probe_cookie_survives(engine):
    c = client()
    probe = c.post("/api/session-probe").json()["probe"]
    result = c.post(
        "/api/demo", headers={"X-Sentinel-Mode": "tab", "X-Sentinel-Probe": probe}
    )
    token = result.json()["tabToken"]
    assert COOKIE not in c.cookies
    missing = c.post("/api/workspace", json={})
    assert (
        missing.status_code == 401
        and missing.json()["detail"]["code"] == "session_required"
    )
    c.headers.update({"X-Sentinel-Session": token})
    result = c.post("/api/workspace", json={"minutes": 5})
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["profile"]["demo"]
    assert result.json()["series"][-1]["at"] - result.json()["series"][0]["at"] == 300
    assert c.post("/api/workspace", json={"minutes": 1000}).status_code == 422
    assert c.post("/api/workspace", json={"user_id": 1}).status_code == 422
    assert c.post("/api/logout").is_success
    assert c.post("/api/workspace", json={}).status_code == 401


def test_restricted_frame_reload_and_logout(engine):
    c = client()
    c.headers["X-Sentinel-Mode"] = "frame"
    result = c.post("/api/demo")
    assert "tabToken" in result.json()
    cookie = result.headers["set-cookie"]
    assert all(
        flag in cookie
        for flag in ["HttpOnly", "Secure", "Partitioned", "SameSite=None"]
    )
    assert c.post("/api/workspace", json={}).status_code == 200
    assert (
        c.post(
            "/api/workspace", json={}, headers={"X-Sentinel-Session": "invalid"}
        ).status_code
        == 401
    )
    logout = c.post("/api/logout")
    assert "Max-Age=0" in logout.headers["set-cookie"]
    assert c.post("/api/workspace", json={}).status_code == 401
