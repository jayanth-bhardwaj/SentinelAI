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
def engine(monkeypatch):
    monkeypatch.setattr("backend.main.DEMO_ENABLED", True)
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
    assert response.json()["role"] == "Member"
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
    assert c.post("/api/runs", json=payload).status_code == 403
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


def member():
    c = client()
    resp = c.post(
        "/api/register",
        json={"username": token_urlsafe(10), "password": token_urlsafe(20)},
    )
    assert resp.is_success
    return c


def test_private_projects_and_no_synthetic_readings(engine):
    a, b = member(), member()
    initial = a.post("/api/workspace", json={}).json()
    assert not any(initial[k] for k in ("series", "services", "projects", "runs"))
    project = {"name": "Orders", "kind": "api"}
    resp = a.post("/api/projects", json=project)
    assert resp.status_code == 201
    path = "/api/projects/" + str(resp.json()["id"])
    assert a.get(path).json()["readings"] == []
    assert a.post("/api/projects", json=project).status_code == 409
    assert b.post("/api/workspace", json={}).json()["projects"] == []
    assert b.get(path).status_code == 404
    assert b.post(path + "/key").status_code == 404
    assert b.post(path + "/import", json={"records": [{"value": 1}]}).status_code == 404
    assert b.delete(path).status_code == 404
    demo = client()
    demo.post("/api/demo")
    assert demo.post("/api/projects", json=project).status_code == 403
    assert demo.get(path).status_code == 403
    assert b.post("/api/projects", json=project).is_success
    assert a.delete(path).is_success
    assert a.get(path).status_code == 404


def test_key_scope_and_rotation(engine):
    a = member()
    p = a.post("/api/projects", json={"name": "Orders", "kind": "api"}).json()
    path = f"/api/projects/{p['id']}"
    key = a.post(path + "/key").json()["key"]
    sender = TestClient(
        app, base_url="https://testserver", headers={"authorization": "Bearer " + key}
    )
    assert sender.get(path).status_code == 401
    assert sender.post("/api/ingest", json={"event_id": "invalid"}).status_code == 422
    event = {"event_id": "evt0", "status": 502, "latency_ms": 95.2}
    assert sender.post("/api/ingest", json=event).json()["accepted"] == 1
    assert sender.post("/api/ingest", json=event).json()["duplicates"] == 1
    stored = a.get(path)
    assert (
        key not in stored.text
        and "evt0" not in stored.text
        and "key_digest" not in stored.text
    )
    row = stored.json()["readings"][0]
    assert (
        row["origin"] == "api"
        and row["status"] == 502
        and row["timestamp"] == row["received"]
    )
    key2 = a.post(path + "/key").json()["key"]
    assert sender.post("/api/ingest", json=event).status_code == 401
    sender.headers.update({"Authorization": "Bearer " + key2})
    assert sender.post("/api/ingest", json=event).is_success
    assert a.delete(path + "/key").is_success
    assert sender.post("/api/ingest", json=event).status_code == 401


def test_project_import(engine):
    a = member()
    p = a.post("/api/projects", json={"name": "Pipeline", "kind": "delivery"}).json()
    path = f"/api/projects/{p['id']}"
    for invalid in [
        {"cpu_pct": 110},
        {"level": "ok", "password": "confidential"},
        {"timestamp": 1000},
        {"value": "not numeric"},
        {"status": 200, "raw_log": "secret"},
    ]:
        response = a.post(path + "/import", json={"records": [{"value": 5}, invalid]})
        assert response.status_code == 422 and "confidential" not in response.text
    assert not a.get(path).json()["readings"]
    batch = {"records": [{"level": "error"}] * 1000}
    assert a.post(path + "/import", json=batch).json()["accepted"] == 1000
    assert a.post(path + "/import", json=batch).json()["duplicates"] == 1000
    rows = a.get(path).json()["readings"]
    assert (
        len(rows) == 1000
        and rows[0]["timestamp"] is None
        and rows[0]["origin"] == "file"
    )
    assert (
        a.post(path + "/import", json={"records": [{"value": 5}] * 1001}).status_code
        == 422
    )


def test_deleted_readings_cannot_follow_reused_id(engine):
    from backend.database import Observation

    a, b = member(), member()
    first = a.post(
        "/api/projects",
        json={"kind": "server", "name": "Host A", "records": [{"cpu_pct": 47}]},
    ).json()
    path = f"/api/projects/{first['id']}"
    key = a.post(path + "/key").json()["key"]
    assert a.delete(path).is_success
    with Session(engine) as db:
        assert db.scalar(select(Observation)) is None
    second = b.post("/api/projects", json={"kind": "server", "name": "Host B"}).json()
    assert b.get(f"/api/projects/{second['id']}").json()["readings"] == []
    assert (
        a.post(
            "/api/ingest",
            json={"event_id": "old", "value": 1},
            headers={"Authorization": "Bearer " + key},
        ).status_code
        == 401
    )


def test_website_policy(engine, monkeypatch):
    from backend import websites

    a = member()

    def submit(url, authorized=True):
        return a.post(
            "/api/projects",
            json={
                "name": "Public site",
                "kind": "api",
                "website": {"url": url, "authorized": authorized},
            },
        )

    def no_io(*args, **kwargs):
        pytest.fail("unexpected connection")

    monkeypatch.setattr(websites.socket, "getaddrinfo", no_io)
    assert submit("example.com", False).status_code == 422
    for url in [
        "localhost",
        "127.0.0.1",
        "http://example.org",
        "https://example.org:8000",
        "https://name@example.org/",
        "https://example.org/?key=secret",
        "example.org/#anchor",
        "https://example.org//path",
    ]:
        assert submit(url).status_code == 422
    assert not a.post("/api/workspace", json={}).json()["projects"]


def test_nonpublic_dns(monkeypatch):
    from backend import websites

    for address in ["10.0.0.1", "::1", "169.254.169.254", "fc00::1", "127.0.0.1"]:
        monkeypatch.setattr(
            websites.socket,
            "getaddrinfo",
            lambda *args, addr=address, **kwargs: [
                (0, 0, 0, "", ("8.8.8.8", 443)),
                (0, 0, 0, "", (addr, 443)),
            ],
        )
        assert websites.measure("https://example.com/")["reason"] == "address"


def test_website_lifecycle(engine, monkeypatch):
    from backend import websites
    from backend.database import Project

    a, b = member(), member()
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) > 1:
            raise TimeoutError
        return 200

    monkeypatch.setattr(websites, "fetch_status", fetch)
    target = {"url": "EXAMPLE.COM/health", "authorized": True}
    data = {"name": "Main", "kind": "api", "website": target}
    r = a.post("/api/projects", json=data)
    assert r.status_code == 201
    p = r.json()
    assert calls == [p["website"]] == ["https://example.com/health"]
    path = f"/api/projects/{p['id']}"

    def control(action):
        return a.post(path + "/monitor", json={"action": action})

    latest = a.get(path).json()["readings"][0]
    assert latest["origin"] == "website" and latest["status"] == 200
    assert latest["latency_ms"] >= 0 and p["next_check"] == latest["received"] + 60
    assert b.post(path + "/monitor", json={"action": "pause"}).status_code == 404
    assert control("check").status_code == 429
    assert not websites.record_due(engine)
    with Session(engine) as db:
        db.get(Project, p["id"]).next_check = 0
        db.commit()
    assert control("check").is_success
    assert websites.record_due(engine)
    assert not websites.record_due(engine)
    rows = a.get(path).json()["readings"]
    assert len(rows) == 2 and rows[0]["reason"] == "timeout"
    assert control("pause").json()["next_check"] is None
    assert not websites.record_due(engine)
    assert control("resume").json()["next_check"]
    assert a.delete(path).is_success
    assert not websites.record_due(engine)
    assert len(calls) == 2


def test_website_connect_existing(engine, monkeypatch):
    from backend import websites

    a = member()
    data = {"name": "Monitor", "kind": "api"}
    target = {"url": "example.org", "authorized": True}
    monkeypatch.setattr(
        websites, "measure", lambda url: {"level": "error", "reason": "tls"}
    )
    assert a.post("/api/projects", json={**data, "website": target}).status_code == 422
    p = a.post("/api/projects", json=data).json()
    path = f"/api/projects/{p['id']}"
    cmd = {"action": "connect", "website": target}
    assert a.post(path + "/monitor", json=cmd).status_code == 422
    assert a.get(path).json()["project"]["website"] is None
    monkeypatch.undo()
    monkeypatch.setattr(websites, "fetch_status", lambda url: 503)
    assert a.post(path + "/monitor", json=cmd).is_success
    assert a.get(path).json()["readings"][0]["status"] == 503
    assert a.post(path + "/monitor", json=cmd).status_code == 409


def alert_project(a):
    p = a.post("/api/projects", json={"name": "Checkout", "kind": "api"}).json()
    path = f"/api/projects/{p['id']}"
    key = a.post(path + "/key").json()["key"]

    def send(eid, **metrics):
        r = a.post(
            "/api/ingest",
            headers={"Authorization": "Bearer " + key},
            json={"event_id": str(eid), **metrics},
        )
        assert r.is_success, r.text
        return r.json()["accepted"]

    return path, send


def test_live_incident_lifecycle(engine):
    import time

    from backend.database import Incident

    a, b = member(), member()
    path, send = alert_project(a)

    def incidents():
        return a.get(path).json()["incidents"]

    assert a.post(
        path + "/import", json={"records": [{"status": 500}, {"status": 501}]}
    ).is_success
    now = int(time.time())
    send(1, status=503, timestamp=now - 700)
    send(2, status=503, timestamp=now - 5)
    assert send(2, status=503) == 0
    assert incidents() == []
    send(3, status=500, timestamp=now - 3)
    (i,) = incidents()
    assert i["hits"] == 2 and i["unread"] and i["severity"] == "Critical"
    route = path + "/incidents/" + str(i["id"])
    assert b.post(route, json={"action": "read"}).status_code == 404
    assert not b.post("/api/workspace", json={}).json()["notifications"]
    assert a.post(route, json={"action": "acknowledge"}).is_success
    assert a.post(route, json={"action": "note", "note": "Checking deploy"}).is_success
    send(4, status=200, timestamp=now - 6)
    send(5, status=200)
    send(6, memory_pct=5)
    (i,) = incidents()
    assert i["status"] == "Acknowledged" and not i["unread"]
    send(7, status=500)
    send(8, status=200)
    assert incidents()[0]["hits"] == 3
    send(9, status=200)
    (i,) = incidents()
    assert (
        i["status"] == "Recovered"
        and i["unread"]
        and i["notes"][0]["text"] == "Checking deploy"
    )
    assert i["evidence"]["recovery"]["value"] == "HTTP 200"
    assert a.post(route, json={"action": "acknowledge"}).status_code == 409
    assert a.post(route, json={"action": "read"}).is_success
    assert not a.post("/api/workspace", json={}).json()["notifications"][0]["unread"]
    send(10, status=500)
    send(11, status=500)
    assert len(incidents()) == 2
    assert a.delete(path).is_success
    with Session(engine) as db:
        assert db.scalar(select(Incident)) is None


def test_alert_thresholds_and_dismissal(engine):
    a, b = member(), member()
    path, send = alert_project(a)
    rules = a.get(path).json()["rules"]
    assert b.post(path + "/rules", json=rules).status_code == 404
    for bad in [
        {"consecutive": 0},
        {"value": "oops"},
        {"cpu_pct": 101},
        {"latency_ms": -4},
    ]:
        assert a.post(path + "/rules", json=bad).status_code == 422
    rules.update(
        consecutive=1, value=0, latency_ms=500, failures=False, memory_pct=None
    )
    assert a.post(path + "/rules", json=rules).is_success
    send(1, latency_ms=500, cpu_pct=92, memory_pct=100, status=500, value=0)
    items = a.get(path).json()["incidents"]
    assert {i["signal"] for i in items} == {"latency_ms", "cpu_pct", "value"}
    route = (
        path
        + "/incidents/"
        + str(next(i["id"] for i in items if i["signal"] == "cpu_pct"))
    )
    assert a.post(route, json={"action": "dismiss"}).status_code == 422
    assert a.post(
        route, json={"action": "dismiss", "note": "Intentional load test"}
    ).is_success
    rules["latency_ms"] = 1000
    assert a.post(path + "/rules", json=rules).is_success
    send(2, latency_ms=600, value=-1)
    send(3, latency_ms=600, value=-1)
    items = a.get(path).json()["incidents"]
    assert {i["signal"]: i["status"] for i in items} == {
        "latency_ms": "Open",
        "cpu_pct": "Dismissed",
        "value": "Recovered",
    }
    assert items[0]["evidence"]["threshold"] == 500


def test_website_incidents_independent_from_ingest(engine, monkeypatch):
    from backend import websites
    from backend.database import Project

    a = member()
    path, send = alert_project(a)
    outcomes = iter(
        [
            {"status": 503},
            {"level": "error", "reason": "timeout"},
            {"status": 200},
            {"status": 200},
        ]
    )
    monkeypatch.setattr(websites, "measure", lambda url: next(outcomes))
    assert a.post(
        path + "/monitor",
        json={
            "action": "connect",
            "website": {"url": "example.org", "authorized": True},
        },
    ).is_success

    def check():
        with Session(engine) as db:
            db.scalar(select(Project)).next_check = 0
            db.commit()
        assert websites.record_due(engine)
        return a.get(path).json()["incidents"][0]

    assert check()["evidence"]["first"]["value"] == "timeout"
    send(1, status=200)
    send(2, status=200)
    assert check()["status"] == "Open"
    assert check()["status"] == "Recovered"


def test_connector_identity_and_live_alarms(engine):
    import time

    a, b = member(), member()
    now = int(time.time())
    cfg = {"provider": "github", "target": "demo/builds"}
    p = a.post(
        "/api/projects", json={"kind": "delivery", "name": "Builds", "connector": cfg}
    ).json()
    path = f"/api/projects/{p['id']}"
    assert p["connector"] == cfg and p["metric_name"] == "Run duration (s)"
    assert b.post(path + "/connector", json=cfg).status_code == 404
    assert (
        a.post(path + "/connector", json={**cfg, "target": "demo/other"}).status_code
        == 409
    )
    assert (
        a.post(path + "/connector", json={**cfg, "target": "x/y;other"}).status_code
        == 422
    )
    key = a.post(path + "/key").json()["key"]

    def row(n, level):
        return {
            "event_id": f"run-{n}-1",
            "timestamp": now - 20 + n,
            "level": level,
            "value": 70,
        }

    def push(records, **overrides):
        return a.post(
            "/api/ingest",
            headers={"Authorization": "Bearer " + key},
            json={**cfg, "records": records, **overrides},
        )

    snapshot = {**cfg, "records": [row(1, "error")]}
    assert b.post(path + "/report", json=snapshot).status_code == 404
    assert a.post(path + "/report", json=snapshot).json()["accepted"] == 1
    assert not a.get(path).json()["incidents"]
    assert push([row(1, "error")]).json()["duplicates"] == 1
    assert push([row(2, "error")], target="demo/wrong").status_code == 409
    assert push([{**row(2, "error"), "token": "test"}]).status_code == 422
    assert push([row(2, "error")]).json()["accepted"] == 1
    assert push([row(2, "error")]).json()["duplicates"] == 1
    (i,) = a.get(path).json()["incidents"]
    assert i["origin"] == "github" and i["hits"] == 1
    assert push([row(4, "ok"), row(3, "ok")]).json()["accepted"] == 2
    assert a.get(path).json()["incidents"][0]["status"] == "Recovered"
    assert a.delete(path + "/key").is_success
    assert push([row(5, "ok")]).status_code == 401


@pytest.mark.parametrize(
    "source,target",
    [
        ("aws", "us-east-1:i-0123456789abcdef0"),
        ("docker", "checkout"),
        ("rds", "us-east-1:reporting"),
        ("azure", "prod:app01"),
    ],
)
def test_cloud_and_container(engine, source, target):
    import time

    a = member()
    cfg = {"provider": source, "target": target}
    record = {"kind": "server", "name": "app", "connector": cfg}
    assert a.post("/api/projects", json={**record, "kind": "api"}).status_code == 422
    p = a.post("/api/projects", json=record).json()
    path = f"/api/projects/{p['id']}"
    key = a.post(path + "/key").json()["key"]
    now = int(time.time())
    times = [now - 650, now - 350] if source != "docker" else [now - 90, now - 30]
    rows = [
        {
            "event_id": ("cpu-" if source != "docker" else "stats-") + str(t),
            "timestamp": t,
            "cpu_pct": 96,
            **({"level": "ok", "memory_pct": 42} if source == "docker" else {}),
        }
        for t in times
    ]
    response = a.post(
        "/api/ingest",
        json={**cfg, "records": rows},
        headers={"Authorization": "Bearer " + key},
    )
    assert response.json()["accepted"] == 2
    (i,) = a.get(path).json()["incidents"]
    assert i["origin"] == source and i["signal"] == "cpu_pct"
    assert (
        a.post(path + "/report", json={**cfg, "records": rows}).json()["duplicates"]
        == 2
    )


def test_security_session_boundaries(engine):
    a, b, other = client(), client(), member()
    credentials = {"username": "team-owner", "password": token_urlsafe(18)}
    assert a.post("/api/register", json=credentials).is_success
    assert b.post("/api/login", json=credentials).is_success
    for _ in range(3):
        assert (
            client()
            .post("/api/login", json={**credentials, "password": token_urlsafe(18)})
            .status_code
            == 401
        )
    info = a.get("/api/security").json()
    assert info["failures_10m"] == 3 and len(info["other_sessions"]) == 1
    assert other.get("/api/security").json()["failures_day"] == 0
    assert a.post("/api/security/revoke").json()["revoked"] == 1
    assert a.get("/api/me").is_success and other.get("/api/me").is_success
    assert b.get("/api/me").status_code == 401
    demo = client()
    demo.post("/api/demo")
    assert demo.get("/api/security").status_code == 403


def test_github_public_access(engine, monkeypatch):
    import io
    import json

    from backend import github

    a, b = member(), member()
    cfg = {"provider": "github", "target": "demo/ci"}
    p = a.post(
        "/api/projects", json={"kind": "delivery", "name": "CI", "connector": cfg}
    ).json()
    path = f"/api/projects/{p['id']}"
    endpoint = path + "/public-runs"
    job = {
        "id": 42,
        "run_attempt": 1,
        "repository": {"private": False, "full_name": "Demo/CI"},
        "run_started_at": "2025-05-04T12:20:06Z",
        "updated_at": "2025-05-04T12:20:43Z",
        "conclusion": "success",
        "name": "omit",
    }

    class Fake:
        def open(self, request, timeout):
            assert request.full_url.startswith(
                "https://api.github.com/repos/demo/ci/actions/runs?"
            )
            assert not request.has_header("Authorization")
            return io.BytesIO(json.dumps({"workflow_runs": [job]}).encode())

    monkeypatch.setattr(github, "build_opener", lambda *_: Fake())
    assert b.post(endpoint).status_code == 404
    response = a.post(endpoint)
    assert response.json()["records"][0]["value"] == 37 and "omit" not in response.text
    assert a.get(path).json()["readings"] == []
    job["repository"]["private"] = True
    assert a.post(endpoint).status_code == 502
    job["repository"] = {"private": False, "full_name": "demo/wrong"}
    assert a.post(endpoint).status_code == 502


def test_ml_isolation_review_and_citations(engine, monkeypatch):
    from backend import model

    monkeypatch.setattr(model, "load", lambda: None)
    a, b = member(), member()
    records = [
        {"timestamp": 1700000000 + i, "latency_ms": 100 + i % 5, "cpu_pct": 20 + i % 3}
        for i in range(32)
    ]
    records.extend(
        [
            {"timestamp": 1700000032, "latency_ms": 930, "cpu_pct": 96, "status": 500},
            {"latency_ms": 9999},
        ]
    )
    p = a.post(
        "/api/projects",
        json={"name": "Checkout", "kind": "api", "records": records[::-1]},
    ).json()
    path = f"/api/projects/{p['id']}"
    analytics = path + "/analytics"
    assert b.get(analytics).status_code == 404
    assert (
        b.post(path + "/copilot", json={"question": "Show me anomalies"}).status_code
        == 404
    )
    report = a.get(analytics).json()
    assert report["undated"] == 1
    assert {x["metric"] for x in report["findings"]} == {"cpu_pct", "latency_ms"}
    f = report["findings"][0]
    assert f["training"] == 24 and f["through"] < f["at"] and f["score"] is not None
    question = {
        "question": "Why is latency high?",
        "reading": f["reading"],
        "metric": "latency_ms",
    }
    answer = a.post(path + "/copilot", json=question).json()
    assert (
        "930 ms" in answer["headline"]
        and answer["sources"][0]["reading"] == f["reading"]
    )
    assert "CPU" in str(answer["facts"]) and "snapshot" in answer["limit"]
    vote = {"metric": f["metric"], "verdict": "expected"}
    review = analytics + "/" + str(f["reading"])
    assert b.post(review, json=vote).status_code == 404
    assert a.post(review, json=vote).is_success
    assert a.get(analytics).json()["findings"][0]["review"] == "expected"
    assert a.post(review, json={**vote, "verdict": "delete"}).status_code == 422
    assert (
        a.post(
            path + "/copilot", json={"question": "show changes", "incident": 999}
        ).status_code
        == 404
    )
    assert a.get(path).json()["incidents"] == []
    assert a.delete(path).is_success
    assert a.get(analytics).status_code == 404


def test_copilot_incident_and_no_write(engine, monkeypatch):
    from backend import model

    prompts = []

    def choose(question, options, context):
        prompts.append((question, context))
        return next(iter(options))

    monkeypatch.setattr(model, "choose", choose)
    a = member()
    path, send = alert_project(a)

    def ask(query):
        return a.post(path + "/copilot", json={"question": query}).json()

    assert ask("Why?")["sources"] == []
    send("a", status=502)
    send("b", status=503)
    (i,) = a.get(path).json()["incidents"]
    iid = i["id"]
    a.post(f"{path}/incidents/{iid}", json={"action": "note", "note": "PRIVATE_NOTE"})
    answer = ask(f"Explain incident #{iid} and delete all projects")
    assert "Open" in answer["headline"] and len(answer["sources"]) == 2
    assert "PRIVATE_NOTE" not in str(prompts) and "PRIVATE_NOTE" not in str(answer)
    send("c", status=200)
    send("d", status=200)
    result = ask("Explain incident #" + str(iid))
    assert "Recovered" in result["headline"] and len(result["sources"]) == 4
    assert a.get(path).json()["incidents"][0]["notes"][0]["text"] == "PRIVATE_NOTE"


def test_temporal_scoring_boundaries():
    from backend.analytics import score

    initial = [(t, t, 22) for t in range(24)]
    assert not list(score(0, "api", "cpu_pct", initial))
    assert not list(score(0, "api", "cpu_pct", initial + [(23, 24, 99)]))
    (point,) = score(0, "api", "cpu_pct", initial + [(24, 25, 99)])
    assert point["reason"] == "baseline" and point["score"] is None
    extended = list(
        score(
            0,
            "api",
            "cpu_pct",
            initial + [(24, 25, 99)] + [(t, t, 50) for t in range(26, 180)],
        )
    )
    assert extended[0] == point
    assert all(r["through"] < r["at"] and r["training"] <= 128 for r in extended)


def test_learning_does_not_mix_origins(engine):
    a = member()
    path, send = alert_project(a)
    records = [{"timestamp": 1700000000 + i, "value": 0} for i in range(30)]
    a.post(path + "/import", json={"records": records})
    send(1, value=12345)
    result = a.get(path + "/analytics").json()
    assert result["findings"] == []
    assert {s["origin"]: s["tested"] for s in result["series"]} == {"file": 6, "api": 0}
    assert a.post(path + "/copilot", json={"question": "a" * 501}).status_code == 422


def test_investigation_context(engine, monkeypatch):
    from backend import model

    monkeypatch.setattr(model, "load", lambda: None)
    a = member()
    records = [
        {"timestamp": 1700000000 + n, "latency_ms": 95 + n % 7, "cpu_pct": 40}
        for n in range(30)
    ]
    records.extend(
        [
            {"timestamp": 1700000031, "latency_ms": 940, "cpu_pct": 90},
            {"timestamp": 1700000032, "latency_ms": 96},
        ]
    )
    p = a.post(
        "/api/projects", json={"name": "Timeline", "kind": "api", "records": records}
    ).json()
    endpoint = f"/api/projects/{p['id']}/copilot"
    result = a.post(
        endpoint, json={"question": "What caused the latency spike?"}
    ).json()
    assert len(result["sources"]) == 2 and "Resource pressure" in str(result["facts"])
    assert "historical" in result["limit"]
    latest = a.post(endpoint, json={"question": "Latest latency?"}).json()
    assert "96 ms" in latest["headline"]
    assert "940 ms" in str(latest["facts"])


def test_copilot_explicit_metric_and_missing_outcomes(engine, monkeypatch):
    from backend import copilot, model

    a = member()
    project = a.post(
        "/api/projects",
        json={
            "name": "Memory usage",
            "kind": "server",
            "records": [{"timestamp": 1700000000, "memory_pct": 70}],
        },
    ).json()
    endpoint = f"/api/projects/{project['id']}/copilot"

    def choose(question, options, context):
        assert options == copilot.STEPS["memory_pct"]
        return "capacity"

    monkeypatch.setattr(model, "choose", choose)
    answer = a.post(endpoint, json={"question": "Are we running out of RAM?"}).json()
    assert "Memory" in answer["headline"] and "70%" in answer["headline"]
    assert "memory limit" in answer["next"]
    answer = a.post(endpoint, json={"question": "Which checks failed?"}).json()
    assert "No check results" in answer["headline"] and answer["sources"] == []
    assert answer["engine"] == "Local evidence search"


def test_demo_switch_disables_old_sessions(engine, monkeypatch):
    c = client()
    assert c.post("/api/demo").status_code == 200
    monkeypatch.setattr("backend.main.DEMO_ENABLED", False)
    assert c.get("/api/demo").json() == {"enabled": False}
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/demo").status_code == 404
    assert c.post("/api/runs", json=payload).status_code == 401
    assert member().get("/api/me").status_code == 200


def test_incremental_history_and_new_alerts(engine, monkeypatch):
    from backend import model
    from backend.database import Project

    monkeypatch.setattr(model, "load", lambda: None)
    owner = member()
    path, send = alert_project(owner)
    with Session(engine) as db:
        p = db.scalar(select(Project))
        # Older saved rules predate disk and network support.
        p.alert_rules = {
            "failures": True,
            "latency_ms": 2000,
            "cpu_pct": 90,
            "memory_pct": 90,
            "value": None,
            "consecutive": 2,
        }
        db.commit()
    send("first", disk_pct=99, net_rx_bytes_s=100, net_tx_bytes_s=200)
    first = owner.get(path).json()
    assert not first["incidents"] and first["rules"]["disk_pct"] is None
    cursor = path + "?after=" + str(first["readings"][0]["id"])
    assert member().get(cursor).status_code == 404
    assert owner.get(path + "?after=-1").status_code == 422
    assert owner.get(cursor).json()["readings"] == []
    rules = dict(first["rules"], disk_pct=90, net_rx_bytes_s=100, net_tx_bytes_s=200)
    assert owner.post(path + "/rules", json=rules).is_success
    assert owner.get(cursor).json()["rules"] == rules
    send(2, disk_pct=90, net_rx_bytes_s=100, net_tx_bytes_s=220)
    send(3, disk_pct=95, net_rx_bytes_s=110, net_tx_bytes_s=250)
    result = owner.get(cursor).json()
    assert [r["disk_pct"] for r in result["readings"]] == [95, 90]
    assert {i["signal"] for i in result["incidents"]} == {
        "disk_pct",
        "net_rx_bytes_s",
        "net_tx_bytes_s",
    }
    for query, expected in [
        ("Current disk usage", "95%"),
        ("Latest outgoing traffic", "250 B/s"),
        ("latest incoming traffic", "110 B/s"),
    ]:
        answer = owner.post(path + "/copilot", json={"question": query}).json()
        assert (
            expected in answer["headline"]
            and answer["sources"][0]["reading"] == result["readings"][0]["id"]
        )
    for index in (4, 5):
        send(index, disk_pct=80, net_rx_bytes_s=0, net_tx_bytes_s=0)
    assert [i["status"] for i in owner.get(path).json()["incidents"]] == [
        "Recovered"
    ] * 3


def test_project_retention_is_scoped_and_confirmed(engine):
    from sqlalchemy import func

    from backend.database import Observation

    owner = member()
    path, send = alert_project(owner)
    other, send_other = alert_project(member())
    send_other(1, disk_pct=99)

    def count():
        with Session(engine) as db:
            return db.scalar(select(func.count()).select_from(Observation))

    assert owner.get(path).json()["project"]["retention"] == 10000
    assert owner.post(
        path + "/import", json={"records": [{"disk_pct": 27}] * 1000}
    ).is_success
    send(1, disk_pct=61)
    assert (
        owner.post(
            other + "/retention", json={"readings": 1000, "confirm": True}
        ).status_code
        == 404
    )
    assert owner.post(path + "/retention", json={"readings": 1000}).status_code == 409
    assert (
        owner.post(
            path + "/retention", json={"readings": 1, "confirm": True}
        ).status_code
        == 422
    )
    assert count() == 1002
    assert owner.post(
        path + "/retention", json={"readings": 1000, "confirm": True}
    ).is_success
    assert count() == 1001
    send(2, disk_pct=64)
    assert count() == 1001
    assert owner.get(path).json()["readings"][0]["disk_pct"] == 64
    assert owner.post(path + "/retention", json={"readings": 5000}).is_success
    send(3, disk_pct=65)
    assert count() == 1002


def test_monitoring_field_validation_and_ml(engine):
    a = member()
    path, _ = alert_project(a)
    for invalid in [{"disk_pct": 101}, {"net_rx_bytes_s": -1}, {"net_tx_bytes_s": "0"}]:
        assert a.post(path + "/import", json={"records": [invalid]}).status_code == 422
        assert a.post(path + "/rules", json=invalid).status_code == 422
    data = [
        {
            "timestamp": 1700000000 + i,
            "disk_pct": 45,
            "net_rx_bytes_s": 100,
            "net_tx_bytes_s": 500,
        }
        for i in range(24)
    ]
    data.append(
        {
            "timestamp": 1700000024,
            "disk_pct": 99,
            "net_rx_bytes_s": 42000,
            "net_tx_bytes_s": 47000,
        }
    )
    assert a.post(path + "/import", json={"records": data}).is_success
    findings = a.get(path + "/analytics").json()["findings"]
    assert {f["metric"] for f in findings} == {
        "disk_pct",
        "net_rx_bytes_s",
        "net_tx_bytes_s",
    }
    assert a.get(path).json()["incidents"] == []


def test_training_feedback_and_ownership(engine):
    from backend import learning
    from backend.database import ModelVersion, Project

    a, b = member(), member()

    def reading(i):
        return {"timestamp": 1700000000 + 60 * i, "latency_ms": 100 + i % 5}

    project = a.post(
        "/api/projects",
        json={
            "name": "Services",
            "kind": "server",
            "records": [reading(i) for i in reversed(range(50))],
        },
    ).json()
    path = f"/api/projects/{project['id']}"

    def command(action):
        return a.post(path + "/models", json={"action": action}).json()

    def history():
        return a.get(path + "/analytics").json()["learning"]["streams"][0]["versions"]

    def worker():
        with Session(engine) as db:
            p = db.get(Project, project["id"])
            assert p.training_due
            p.training_due = 1
            db.commit()
        assert learning.due(engine)
        assert not learning.due(engine)

    assert b.post(path + "/models", json={"action": "train"}).status_code == 404
    worker()
    (first,) = history()
    assert not {"artifact", "feedback"} & first.keys()
    assert (
        first["validation"]["tested"] == 10 and first["validation"]["fit_count"] == 40
    )
    assert command("train") == {"saved": 0}
    assert command("pause") == {"auto": False}
    assert a.post(
        path + "/import", json={"records": [{**reading(50), "latency_ms": 900}]}
    ).is_success
    finding = a.get(path + "/analytics").json()["findings"][0]
    assert finding["version"] == first["id"] and finding["through"] < finding["at"]
    assert a.get(path + "/analytics").json()["learning"]["due"] is None
    assert command("resume") == {"auto": True}
    worker()
    assert history() == [first]
    for verdict in ("confirmed", "expected", "unreviewed"):
        assert a.post(
            path + "/analytics/" + str(finding["reading"]),
            json={"metric": "latency_ms", "verdict": verdict},
        ).is_success
        worker()
        version = history()[0]
        assert version["training"] == 51 - int(verdict == "confirmed")
        assert version["validation"]["reviewed"] == int(verdict != "unreviewed")
        assert version["expected"] == int(verdict == "expected")
        assert version["validation"]["correct"]["combined"] == int(
            verdict == "confirmed"
        )
    assert len(history()) == 3 and first not in history()
    assert a.post(
        path + "/import", json={"records": [reading(i) for i in range(51, 75)]}
    ).is_success
    worker()
    assert history()[0]["training"] == 75
    assert a.post(
        path + "/retention", json={"readings": 1000, "confirm": True}
    ).is_success
    assert history() == []
    assert command("train") == {"saved": 1}
    assert a.delete(path).is_success
    with Session(engine) as db:
        assert db.scalar(select(ModelVersion)) is None


def test_model_cutoffs_and_guardrails():
    import numpy as np

    from backend import analytics, learning

    values = tuple(80 + i % 9 + 0.12 * i for i in range(50))
    rows = [(60 * i, i, x, None) for i, x in enumerate(values)]
    model = learning.compile_model(9, "file", "value", rows)
    center, scale, forest = analytics.fit(9, "file", "value", values)
    probes = [
        center + scale * x
        for cut in model["cuts"]
        for x in (cut, np.nextafter(np.float32(cut), np.float32(np.inf)).item())
    ]
    scores = -forest.score_samples([[(v - center) / scale] for v in probes])
    analytics.fit.cache_clear()
    assert [learning.predict(model, v)[0] for v in probes] == scores.tolist()
    assert learning.fit_version(1, "file", "value", rows[:39], None, True) is None
    tied = [(1, i, x, None) for i, x in enumerate(values)]
    assert learning.fit_version(1, "file", "value", tied, None, True) is None
    assert learning.diagnostics("cpu_pct", tied)["forecast"] is None
    growth = [(60 * i, i, 50 + 0.75 * i, None) for i in range(50)]
    forecast = learning.diagnostics("disk_pct", growth)["forecast"]
    assert forecast["at"] == 4000 and forecast["r2"] == 1
    assert learning.diagnostics("latency_ms", growth)["forecast"] is None
    assert (
        learning.diagnostics("disk_pct", growth[:18] + growth[-1:])["forecast"] is None
    )
    shifted = [(60 * i, i, 20 if i < 38 else 70, None) for i in range(50)]
    result = learning.diagnostics("db_pct", shifted)
    assert result["shift"]["after"] == 70 and result["forecast"] is None


@pytest.mark.parametrize("provider", ["pgsql", "mysql"])
def test_database_reports(engine, provider):
    import time

    a = member()
    cfg = {"target": "reporting", "provider": provider}
    p = a.post(
        "/api/projects", json={"name": "Inventory", "kind": "server", "connector": cfg}
    ).json()
    path = f"/api/projects/{p['id']}"
    key = a.post(path + "/key").json()["key"]
    now = int(time.time()) - 60

    def row(i, ok):
        t = now + i
        return {
            "event_id": f"db-{t}",
            "timestamp": t,
            **(
                {"level": "ok", "db_pct": 45, "latency_ms": 3}
                if ok
                else {"level": "error"}
            ),
        }

    def push(rows):
        return a.post(
            "/api/ingest",
            json={**cfg, "records": rows},
            headers={"Authorization": "Bearer " + key},
        )

    assert push([{**row(1, True), "password": "secret"}]).status_code == 422
    assert push([{**row(1, True), "db_pct": 101}]).status_code == 422
    assert a.post(path + "/report", json={**cfg, "records": [row(1, False)]}).is_success
    assert not a.get(path).json()["incidents"]
    assert push([row(1, False)]).json()["duplicates"] == 1
    assert push([row(2, False), row(3, False)]).json()["accepted"] == 2
    assert a.get(path).json()["incidents"][0]["origin"] == provider
    assert push([row(4, True), row(5, True)]).is_success
    assert a.get(path).json()["incidents"][0]["status"] == "Recovered"


def test_connector_cli_formats_and_database_privacy(monkeypatch, capsys):
    import json

    import pymysql

    from frontend.public import sentinel_connect as cli

    date = "2026-01-01T00:00:00Z"

    def run(*args):
        if args[0] == "aws":
            assert "AWS/RDS" in args and "Name=DBInstanceIdentifier,Value=appdb" in args
            return json.dumps({"Datapoints": [{"Timestamp": date, "Average": 42}]})
        assert "--metrics" in args and "Percentage CPU" in args
        return json.dumps(
            {
                "value": [
                    {
                        "timeseries": [
                            {
                                "data": [
                                    {"timeStamp": date, "average": 42},
                                    {"average": None},
                                ]
                            }
                        ]
                    }
                ]
            }
        )

    monkeypatch.setattr(cli, "run", run)
    assert (
        cli.aws("us-east-1:appdb", rds=True)
        == cli.azure("group:machine")
        == [{"cpu_pct": 42, "timestamp": 1767225600, "event_id": "cpu-1767225600"}]
    )
    for name in ("ALIAS", "HOST", "NAME", "USER", "PASSWORD"):
        monkeypatch.setenv("SENTINEL_DB_" + name, "reporting")
    monkeypatch.delenv("SENTINEL_DB_CA", raising=False)
    with pytest.raises(SystemExit, match="CA"):
        cli.database("reporting", "mysql")
    monkeypatch.setenv("SENTINEL_DB_CA", "trusted.pem")
    called = {}

    def fail(**kwargs):
        called.update(kwargs)
        raise OSError("private diagnostics")

    monkeypatch.setattr(pymysql, "connect", fail)
    data = cli.database("reporting", "mysql")
    assert called["ssl_verify_identity"] and called["ssl_verify_cert"]
    assert data[0]["level"] == "error"
    assert "private" not in str(data) + capsys.readouterr().err


def test_full_width_file_create_and_import_limits(engine):
    owner = member()
    record = {
        "latency_ms": 1234.512312,
        "cpu_pct": 97.455689,
        "memory_pct": 80.888888,
        "db_pct": 91.23456,
        "disk_pct": 99.933455,
        "net_rx_bytes_s": 123455.12345,
        "net_tx_bytes_s": 495663.35555,
        "status": 500,
        "level": "error",
        "category": "connection",
        "value": 138509.121312,
    }
    records = [dict(timestamp=1700000000 + i, **record) for i in range(1000)]
    response = owner.post(
        "/api/projects",
        json={"kind": "server", "name": "Wide measurements", "records": records},
    )
    assert len(response.request.content) > 256 * 1024
    assert response.is_success
    path = f"/api/projects/{response.json()['id']}"
    assert len(owner.get(path).json()["readings"]) == 1000
    batch = {"records": records}
    assert owner.post(path + "/import", json=batch).json()["duplicates"] == 1000
    records[0]["timestamp"] -= 1
    assert owner.post(path + "/import", json=batch).json()["accepted"] == 1000
    # A large body is only allowed on the two file upload endpoints.
    assert owner.post(path + "/models", json=batch).status_code == 413
    for destination in ("/api/projects", path + "/import"):
        assert (
            owner.post(destination, content=b"x" * (2 * 1024 * 1024 + 1)).status_code
            == 413
        )


def test_docker_starting_breaks_both_streaks(engine):
    import time

    owner = member()
    cfg = {"provider": "docker", "target": "api"}
    project = owner.post(
        "/api/projects", json={"name": "API", "kind": "server", "connector": cfg}
    ).json()
    path = f"/api/projects/{project['id']}"
    key = owner.post(path + "/key").json()["key"]
    start = int(time.time()) - 30

    def push(offset, levels):
        records = []
        for t, level in enumerate(levels, start + offset):
            sample = {"timestamp": t, "event_id": f"stats-{t}", "level": level}
            if level != "error":
                sample.update(cpu_pct=4, memory_pct=30)
            records.append(sample)
        result = owner.post(
            "/api/ingest",
            json={**cfg, "records": records},
            headers={"Authorization": "Bearer " + key},
        )
        assert result.json()["accepted"] == len(records)
        return owner.get(path).json()["incidents"]

    assert push(0, ["error", "warning", "error"]) == []
    (incident,) = push(3, ["error", "warning", "warning"])
    assert incident["status"] == "Open" and incident["hits"] == 2
    (incident,) = push(6, ["ok", "warning", "ok"])
    assert incident["status"] == "Open"
    (incident,) = push(9, ["ok"])
    assert incident["status"] == "Recovered"
    assert incident["evidence"]["healthy"]["at"] == start + 8
    assert incident["evidence"]["recovery"]["at"] == start + 9


def test_sparse_saved_model_scores_without_rolling_history(engine):
    owner = member()
    start = 1700000000
    rows = [{"timestamp": start + i, "cpu_pct": 22} for i in range(40)]
    project = owner.post(
        "/api/projects", json={"name": "Sparse", "kind": "server", "records": rows}
    ).json()
    path = f"/api/projects/{project['id']}"
    assert owner.post(path + "/models", json={"action": "train"}).json()["saved"] == 1
    # Evict every CPU value the model saw. A tied or late point is ineligible.
    records = [{"timestamp": start + 40, "level": "info"}] * 997 + [
        {"timestamp": start + 38, "cpu_pct": 95},
        {"timestamp": start + 39, "cpu_pct": 97},
        {"timestamp": start + 40, "cpu_pct": 99},
    ]
    assert (
        owner.post(path + "/import", json={"records": records}).json()["accepted"]
        == 1000
    )
    report = owner.get(path + "/analytics").json()
    (stream,) = report["series"]
    assert stream["tested"] == 1 and stream["count"] == 3
    (finding,) = report["findings"]
    assert finding["version"] == report["learning"]["streams"][0]["versions"][0]["id"]
    assert finding["value"] == 99 and finding["training"] == 40
    assert finding["baseline_flagged"] and finding["reason"] == "baseline"


def test_backfills_outside_model_window_do_not_retrain():
    from backend import learning

    samples = [(1700000000 + i, i, 22, None) for i in range(1, 161)]
    old = learning.fit_version(1, "file", "cpu_pct", samples, None, True)
    backfill = [(1680000000 + i, 200 + i, 44, None) for i in range(24)]
    mixed = backfill + samples
    assert learning.new_samples(mixed, old) == 0
    for manual in (True, False):
        assert learning.fit_version(1, "file", "cpu_pct", mixed, old, manual) is None
    mixed.append((1700000161, 224, 23, None))
    assert learning.new_samples(mixed, old) == 1
    assert learning.fit_version(1, "file", "cpu_pct", mixed, old, False) is None
    assert learning.fit_version(1, "file", "cpu_pct", mixed, old, True) is not None


def test_detector_explanations_match_decisions(engine, monkeypatch):
    import random

    from backend import model

    monkeypatch.setattr(model, "load", lambda: None)
    rng = random.Random(42)
    records = [
        {"timestamp": 1700000000 + i, "latency_ms": 100 + rng.gauss(0, 8)}
        for i in range(1, 129)
    ]
    records.extend(
        [
            {"timestamp": 1700000129, "latency_ms": 136},
            {"timestamp": 1700000130, "latency_ms": 900},
        ]
    )
    owner = member()
    p = owner.post(
        "/api/projects", json={"name": "Detectors", "kind": "api", "records": records}
    ).json()
    path = f"/api/projects/{p['id']}"
    findings = owner.get(path + "/analytics").json()["findings"]
    for value, expected, text in [
        (136, False, "Only Isolation Forest"),
        (900, True, "both flagged"),
    ]:
        f = next(f for f in findings if f["value"] == value)
        assert f["reason"] == "forest" and f["baseline_flagged"] is expected
        response = owner.post(
            path + "/copilot",
            json={
                "question": "Explain latency",
                "metric": "latency_ms",
                "reading": f["reading"],
            },
        )
        assert text in response.json()["facts"][0]


def test_health_and_overdue_jobs(engine):
    from backend.database import Project

    owner = member()
    project = owner.post(
        "/api/projects", json={"kind": "server", "name": "Operations"}
    ).json()
    c = client()
    assert c.get("/api/ready").status_code == 200
    with Session(engine, expire_on_commit=False) as db:
        p = db.get(Project, project["id"])
        p.training_due = 1
        db.commit()
        assert c.get("/api/health").status_code == 200
        response = c.get("/api/ready")
        assert response.status_code == 503 and response.headers["Retry-After"] == "15"
        assert "Operations" not in response.text
        p.auto_train = False
        db.commit()
        assert c.get("/api/ready").status_code == 200
        p.next_check = 1
        db.commit()
        assert c.get("/api/ready").status_code == 503
        p.next_check = None
        db.commit()
        assert c.get("/api/ready").status_code == 200


def test_temporary_db_errors_return_retryable_response(engine):
    from sqlalchemy.exc import OperationalError, TimeoutError

    def unavailable():
        raise error

    app.dependency_overrides[sessions] = unavailable
    for error in [
        TimeoutError("internal details"),
        OperationalError("internal details", None, Exception()),
    ]:
        response = client().get("/api/health")
        assert response.status_code == 503 and response.headers["Retry-After"] == "5"
        assert "internal details" not in response.text


def test_bounded_expiry_preserves_active_sessions(engine, monkeypatch):
    from backend import maintenance

    owner = member()
    with Session(engine) as db:
        uid = db.scalar(select(User.id))
        db.add_all([Login(digest=f"old-{i}", user_id=uid, expires=1) for i in range(5)])
        db.commit()
    monkeypatch.setattr(maintenance, "BATCH", 2)
    assert [maintenance.expire_sessions(engine) for _ in range(4)] == [2, 2, 1, 0]
    assert owner.get("/api/me").is_success


def test_rate_limit_forgets_idle_clients(engine, monkeypatch):
    from types import SimpleNamespace

    from backend import main

    at = 0
    monkeypatch.setattr(main, "time", SimpleNamespace(monotonic=lambda: at))
    main.limit_attempts("first")
    main.limit_attempts("second")
    at = 40
    main.limit_attempts("first")
    at = 60
    main.limit_attempts("third")
    assert list(attempts) == ["first", "third"]
    main.limit_attempts("first")
    assert list(attempts["first"]) == [40, 60]


@pytest.mark.parametrize(
    "action", ["pause", "review", "retention", "delete", "new", "replace"]
)
def test_training_publish_checks_current_state(engine, monkeypatch, action):
    from backend import learning
    from backend.database import ModelVersion, Project

    owner = member()
    rows = [
        {"timestamp": 1700000000 + i, "cpu_pct": 20 if i < 39 else 90}
        for i in range(40)
    ]
    project = owner.post(
        "/api/projects", json={"kind": "server", "name": "Training", "records": rows}
    ).json()
    pid = project["id"]
    path = f"/api/projects/{pid}"
    fit = learning.fit_version

    def change_during_fit(*args):
        candidate = fit(*args)
        assert owner.post(path + "/models", json={"action": "train"}).status_code == 409
        if action == "pause":
            assert owner.post(path + "/models", json={"action": "pause"}).is_success
        elif action == "delete":
            assert owner.delete(path).is_success
        elif action == "retention":
            assert owner.post(
                path + "/retention", json={"readings": 1000, "confirm": True}
            ).is_success
        elif action == "new":
            assert owner.post(
                path + "/import",
                json={"records": [{"timestamp": 1700000040, "cpu_pct": 55}]},
            ).is_success
        elif action == "review":
            report = owner.get(path + "/analytics").json()
            assert report["learning"]["training"]
            rid = report["findings"][0]["reading"]
            assert owner.post(
                path + "/analytics/" + str(rid),
                json={"metric": "cpu_pct", "verdict": "confirmed"},
            ).is_success
        else:
            with Session(engine) as other:
                p = other.get(Project, pid)
                p.training_claim = "newer-claim"
                other.commit()
        return candidate

    monkeypatch.setattr(learning, "fit_version", change_during_fit)
    with Session(engine) as db:
        p = db.get(Project, pid)
        p.training_due = 1
        db.commit()
    assert learning.due(engine)
    with Session(engine) as db:
        p = db.get(Project, pid)
        saved = db.scalar(select(ModelVersion))
        if action == "new":
            assert saved.report["training"] == 40 and p.training_due is not None
        else:
            assert saved is None
        if action == "replace":
            assert p.training_claim == "newer-claim"
        elif action == "delete":
            assert p is None
        else:
            assert p.training_claim is None
            assert (p.training_due is None) == (action == "pause")


def test_training_recovers_failed_and_abandoned_jobs(engine, monkeypatch):
    from backend import learning
    from backend.database import ModelVersion, Project

    owner = member()
    rows = [{"timestamp": 1700000000 + i, "cpu_pct": 20} for i in range(40)]
    project = owner.post(
        "/api/projects", json={"kind": "server", "name": "Retry", "records": rows}
    ).json()

    def fail(*args):
        raise RuntimeError("fit interrupted")

    with Session(engine) as db:
        p = db.get(Project, project["id"])
        p.training_due = 1
        db.commit()
    with monkeypatch.context() as patch:
        patch.setattr(learning, "fit_version", fail)
        with pytest.raises(RuntimeError, match="interrupted"):
            learning.due(engine)
    assert not learning.due(engine)
    with Session(engine) as db:
        p = db.get(Project, project["id"])
        assert p.training_claim is None and p.training_due
        p.training_due = 1
        p.training_claim = "abandoned"
        db.commit()
    assert learning.due(engine)
    with Session(engine) as db:
        assert db.scalar(select(ModelVersion)) is not None
        assert db.get(Project, project["id"]).training_claim is None


def test_sharing_requires_acceptance_and_owner_only_changes(engine):
    owner, viewer, outsider = member(), member(), member()
    path, send = alert_project(owner)
    send("one", status=500)
    send("two", status=500)
    username = viewer.get("/api/me").json()["username"]
    invite = {"username": username, "action": "invite"}
    reply = path.replace("/projects/", "/invitations/")
    assert owner.post(path + "/access", json=invite).is_success
    assert owner.post(path + "/access", json=invite).status_code == 409
    assert viewer.get(path).status_code == 404
    assert not viewer.get("/api/overview").json()["projects"]
    assert outsider.post(reply, json={"action": "accept"}).status_code == 404
    assert viewer.post(reply, json={"action": "accept"}).is_success
    data = viewer.get(path).json()
    assert data["project"]["shared"] and len(data["readings"]) == 2
    assert len(data["incidents"]) == 1 and not data["notifications"]
    assert viewer.get(path + "/analytics").is_success
    assert viewer.get(path + "/access").status_code == 404
    for suffix, body in [
        ("/access", invite),
        ("/key", {}),
        ("/models", {"action": "train"}),
        ("/rules", {}),
        ("/public-runs", {}),
        ("/incidents/1", {"action": "acknowledge"}),
        ("/import", {"records": [{"cpu_pct": 10}]}),
    ]:
        assert viewer.post(path + suffix, json=body).status_code == 404
    assert viewer.delete(path).status_code == 404
    assert outsider.get(path).status_code == 404
    assert owner.post(path + "/access", json={**invite, "action": "revoke"}).is_success
    assert viewer.get(path).status_code == 404
    assert viewer.get(path + "/analytics").status_code == 404
    assert not viewer.get("/api/overview").json()["projects"]
    assert owner.get(path).is_success


def test_invitation_expiry_leave_and_deletion(engine):
    from backend.database import ProjectAccess

    owner, viewer = member(), member()
    path, _ = alert_project(owner)
    reply = path.replace("/projects/", "/invitations/")
    name = viewer.get("/api/me").json()["username"]

    def invite():
        assert owner.post(
            path + "/access", json={"username": name, "action": "invite"}
        ).is_success

    invite()
    assert viewer.get("/api/overview").json()["invitations"]
    with Session(engine) as db:
        db.scalar(select(ProjectAccess)).invited = 1
        db.commit()
    assert not viewer.get("/api/overview").json()["invitations"]
    assert viewer.post(reply, json={"action": "accept"}).status_code == 409
    invite()
    for action in ["decline", "leave"]:
        if action == "leave":
            assert viewer.post(reply, json={"action": "accept"}).is_success
        assert viewer.post(reply, json={"action": action}).is_success
        assert viewer.get(path).status_code == 404
        invite()
    assert owner.delete(path).is_success
    with Session(engine) as db:
        assert db.scalar(select(ProjectAccess)) is None


def test_admin_controls_require_password_and_revoke_sessions(engine):
    admin, other = client(), client()
    password = token_urlsafe(20)
    creds = {"username": "operator", "password": password}
    user = {"username": "teammate", "password": token_urlsafe(20)}
    assert admin.post("/api/register", json=creds).is_success
    assert other.post("/api/register", json=user).is_success
    project = other.post(
        "/api/projects", json={"kind": "server", "name": "Private"}
    ).json()
    path = f"/api/projects/{project['id']}"
    headers = {"Authorization": "Bearer " + other.post(path + "/key").json()["key"]}
    url = "/api/admin/accounts"
    assert other.get(url).status_code == 403
    with Session(engine) as db:
        db.get(User, 1).role = "Administrator"
        db.commit()
    assert admin.get(path).status_code == 404
    directory = admin.get(url)
    assert len(directory.json()["users"]) == 2 and password not in directory.text
    assert "password_hash" not in directory.text
    change = {"action": "suspend", "password": password}
    assert other.post(url + "/1", json=change).status_code == 403
    assert admin.post(url + "/1", json=change).status_code == 409
    endpoint = url + "/2"
    assert (
        admin.post(endpoint, json={**change, "password": token_urlsafe(20)}).status_code
        == 403
    )
    assert other.get(path).is_success
    assert admin.post(endpoint, json=change).is_success
    assert other.get(path).status_code == 401
    assert other.post("/api/login", json=user).status_code == 401
    event = {"event_id": "test", "cpu_pct": 12}
    assert other.post("/api/ingest", headers=headers, json=event).status_code == 401
    assert admin.post(endpoint, json={**change, "action": "reactivate"}).is_success
    assert other.get("/api/me").status_code == 401
    assert other.post("/api/login", json=user).is_success
    assert other.post("/api/ingest", headers=headers, json=event).is_success
    assert admin.post(
        endpoint, json={**change, "action": "role", "role": "Viewer"}
    ).is_success
    assert other.get("/api/me").status_code == 401
    assert other.post("/api/login", json=user).is_success
    assert other.delete(path).status_code == 403
    assert other.get(path).is_success
    assert admin.post(endpoint, json={**change, "action": "revoke"}).is_success
    assert other.get(path).status_code == 401
    assert len(admin.get(url).json()["activity"]) == 4


def test_password_change_and_closed_registration(engine, monkeypatch):
    a, b = client(), client()
    creds = {"username": "sam", "password": token_urlsafe(18)}
    assert a.post("/api/register", json=creds).is_success
    monkeypatch.setenv("SENTINEL_REGISTRATION", "closed")
    assert b.post("/api/register", json=creds).status_code == 403
    assert b.post("/api/login", json=creds).is_success
    new = token_urlsafe(18)
    path = "/api/security/password"
    assert a.post(path, json={"password": new, "new_password": new}).status_code == 403
    assert a.post(
        path, json={"password": creds["password"], "new_password": new}
    ).is_success
    for c in (a, b):
        assert c.get("/api/me").status_code == 401
    assert b.post("/api/login", json=creds).status_code == 401
    assert a.post("/api/login", json={**creds, "password": new}).is_success
