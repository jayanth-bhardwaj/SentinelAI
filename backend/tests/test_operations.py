"""End-to-end HTTP contracts with a disposable database and stubbed destinations."""

import json
import os
import time

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import delivery
from backend.database import Delivery, Incident, Project
from backend.tests.test_api import engine as engine  # noqa: PLC0414 - pytest fixture
from backend.tests.test_api import member
from frontend.public import sentinel_stream as stream


def project(c):
    root = c.post("/api/projects", json={"name": "Checkout", "kind": "api"}).json()
    path = "/api/projects/" + str(root["id"])
    token = c.post(path + "/key").json()["key"]
    return path, {"Authorization": "Bearer " + token}


def send(c, h, *events):
    return c.post("/api/ingest", json={"events": list(events)}, headers=h)


def test_workspace_and_traces(engine):
    c = member()
    viewer = member()
    name = viewer.get("/api/me").json()["username"]
    root, h = project(c)
    body = {"project": {"name": "Billing", "kind": "server"}, "environment": "staging"}
    child = c.post(root + "/services", json=body)
    assert child.status_code == 201
    sid = child.json()["id"]
    path = f"/api/projects/{sid}"
    assert child.json()["parent_id"] == 1
    assert c.post(path + "/services", json=body).status_code == 422
    assert c.delete(root).status_code == 409
    assert c.post(root + "/operations", json={"dependencies": [sid]}).is_success
    assert c.post(path + "/operations", json={"dependencies": [1]}).status_code == 409
    assert c.post(path + "/operations", json={"dependencies": [700]}).status_code == 422
    assert viewer.get(path + "/operations").status_code == 404
    assert c.post(
        root + "/access", json={"action": "invite", "username": name}
    ).is_success
    assert viewer.get(path + "/explore").status_code == 404
    assert viewer.post("/api/invitations/1", json={"action": "accept"}).is_success
    assert viewer.get(path + "/operations").json()["services"][1]["shared"]
    assert viewer.post(path + "/operations", json={}).status_code == 404
    assert (
        c.post(
            path + "/access", json={"action": "invite", "username": name}
        ).status_code
        == 409
    )
    h2 = {"Authorization": "Bearer " + c.post(path + "/key").json()["key"]}
    event = {
        "event_id": "1",
        "kind": "request",
        "trace_id": "order-3",
        "span_id": "s1",
        "timestamp": int(time.time()),
        "route": "/checkout",
        "status": 500,
        "latency_ms": 800,
    }
    assert send(c, h, event).json()["accepted"] == 1
    assert send(c, h, event).json()["duplicates"] == 1
    assert send(
        c, h2, {**event, "span_id": "s2", "parent_span": "s1", "status": 200}
    ).is_success
    assert send(c, h, {**event, "headers": "ignored?"}).status_code == 422
    assert send(c, h, {**event, "route": "/checkout?query"}).status_code == 422
    result = viewer.get(
        root + "/explore?all_services=true&trace=order-3&route=/checkout"
    ).json()
    assert [r["service"] for r in result["rows"]] == [sid, 1]
    assert len(c.get(root + "/explore").json()["rows"]) == 1
    assert c.get(root + "/window").json()["errors"] == 1
    assert c.get(path + "/window").json()["errors"] == 0
    assert not c.get(root).json()["incidents"]
    assert c.post(
        root + "/access", json={"action": "revoke", "username": name}
    ).is_success
    assert viewer.get(path + "/explore").status_code == 404
    assert c.delete(path).is_success
    assert c.get(root + "/operations").json()["services"][0]["dependencies"] == []
    assert c.delete(root).is_success


def test_detection_and_patch_flow(engine):
    c = member()
    path, h = project(c)
    now = int(time.time())

    def event(n, kind="auth_failure", actor="alias1"):
        return {
            "kind": "security",
            "actor": actor,
            "event_id": str(n),
            "timestamp": now,
            "event": kind,
        }

    assert send(
        c, h, *[event(n) for n in range(4)], event(5, actor="alias2")
    ).is_success
    assert not c.get(path).json()["incidents"]
    assert send(c, h, {**event(6), "timestamp": now - 3600}).is_success
    assert not c.get(path).json()["incidents"]
    assert send(c, h, event(7), event(8, "auth_success")).is_success
    cases = c.get(path + "/operations").json()["cases"]
    assert {i["signal"] for i in cases} == {"auth_failure", "login_after_failures"}
    assert send(c, h, event(7)).json()["duplicates"] == 1
    assert send(
        c,
        h,
        {
            "kind": "advisory",
            "timestamp": now,
            "event_id": "ad1",
            "advisory": "CVE-example",
            "installed": "1.0",
            "fixed": "1.1",
            "package": "sample",
            "severity": "high",
        },
    ).is_success
    case = c.get(path + "/operations").json()["cases"][0]
    assert case["advisory"]["fixed"] == "1.1"
    posture = c.get(path + "/posture").json()
    assert posture["services"][0]["counts"]["auth_failure"] == 7
    assert len(posture["open_cases"]) == 3
    assert member().get(path + "/posture").status_code == 404
    route = path + "/incidents/" + str(case["id"]) + "/triage"
    payload = {
        "priority": "P1",
        "patch": "scheduled",
        "resolution": "Upgrade confirmed",
        "close": True,
    }
    assert c.post(route, json=payload).status_code == 422
    assert (
        c.post(
            route, json={**payload, "patch": "verified", "assignee": "unknown"}
        ).status_code
        == 422
    )
    assert c.post(route, json={**payload, "patch": "verified"}).is_success
    assert c.get(path).json()["incidents"][-1]["status"] == "Resolved"
    assert c.post(path + "/rules", json={"consecutive": 1}).is_success


def test_gap_escalation_and_dispatch(engine, monkeypatch):
    c = member()
    path, h = project(c)
    monkeypatch.setenv(
        "SENTINEL_DESTINATIONS",
        json.dumps({"1": {"webhook": "https://invalid.example/notify"}}),
    )
    assert (
        c.post(
            path + "/operations", json={"mute_from": 20, "mute_until": 10}
        ).status_code
        == 422
    )
    assert c.post(path + "/operations", json={"channels": ["slack"]}).status_code == 422
    assert c.post(
        path + "/operations",
        json={"channels": ["webhook"], "heartbeat": 30, "escalation": 1},
    ).is_success
    with Session(engine) as db:
        db.get(Project, 1).heartbeat_due = 1
        db.commit()
    delivery.sweep(engine)
    delivery.sweep(engine)
    assert len(c.get(path).json()["incidents"]) == 1
    with Session(engine) as db:
        i = db.scalar(select(Incident))
        assert i.signal == "silence"
        i.escalate_at = 1
        db.commit()
    delivery.sweep(engine)
    assert c.get(path).json()["incidents"][0]["triage"]["priority"] == "P1"
    messages = []
    monkeypatch.setattr(delivery, "transmit", lambda *args: messages.append(args[-1]))
    while delivery.send_one(engine):
        pass
    assert [m["event"] for m in messages] == ["opened", "escalated"]
    assert c.post(
        "/api/ingest", headers=h, json={"event_id": "old", "timestamp": 1, "value": 2}
    ).is_success
    assert not c.get(path).json()["incidents"][0]["ended"]
    assert c.post(
        "/api/ingest", headers=h, json={"event_id": "new", "value": 2}
    ).is_success
    assert c.get(path).json()["incidents"][0]["status"] == "Recovered"

    def reject(*args):
        raise OSError()

    monkeypatch.setattr(delivery, "transmit", reject)
    assert delivery.send_one(engine)
    with Session(engine) as db:
        job = db.scalar(select(Delivery).filter_by(event="recovered"))
        assert job.status == "retry" and job.due > time.time()
    assert c.post(
        path + "/operations",
        json={"channels": ["webhook"], "mute_until": int(time.time()) + 300},
    ).is_success
    for i in range(2):
        assert c.post(
            "/api/ingest", headers=h, json={"event_id": str(i), "status": 500}
        ).is_success
    assert c.get(path).json()["incidents"][0]["muted"]
    assert len(c.get(path + "/operations").json()["deliveries"]) == 3


def test_delivery_ids_survive_cleanup(engine):
    project(member())
    with Session(engine) as db:
        service = db.get(Project, 1)
        service.ops = {"channels": ["webhook"], "heartbeat": 30}
        service.heartbeat_due = 1
        db.commit()
    delivery.sweep(engine)
    with Session(engine) as db:
        job = db.scalar(select(Delivery))
        first_id = job.id
        job.created, job.due, job.status = 1, None, "sent"
        db.commit()
    delivery.sweep(engine)
    with Session(engine) as db:
        assert db.scalar(select(Delivery)) is None
        delivery.notify(db, db.get(Project, 1), db.scalar(select(Incident)), "escalated")
        db.commit()
        assert db.scalar(select(Delivery.id)) > first_id


def test_adapters(monkeypatch):
    span = {
        "kind": 2,
        "name": "private",
        "startTimeUnixNano": "1000000000",
        "endTimeUnixNano": "1015000000",
        "traceId": "aa",
        "spanId": "bb",
        "attributes": [
            {"key": "http.route", "value": {"stringValue": "/health"}},
            {"key": "http.response.status_code", "value": {"intValue": 200}},
        ],
    }
    event = next(stream.otlp({"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}))
    assert event["latency_ms"] == 15 and "private" not in str(event)
    assert "body" not in stream.structured({"kind": "log", "body": "sensitive"})
    report = {
        "results": [
            {
                "packages": [
                    {
                        "package": {"name": "lib", "version": "2"},
                        "vulnerabilities": [
                            {"id": "ref", "database_specific": {"severity": "HIGH"}}
                        ],
                    }
                ]
            }
        ]
    }
    assert next(stream.advisories(report, 1))["severity"] == "high"
    monkeypatch.setattr(
        stream,
        "run",
        lambda *args: '{"status":{"containerStatuses":[{"restartCount":3}]}}',
    )
    assert stream.sample("kubernetes", "team/api")["events"][0]["value"] == 3
    monkeypatch.setenv("SENTINEL_PROMETHEUS", "https://metrics.example")
    monkeypatch.setattr(
        stream, "fetch", lambda *args: {"data": {"result": [{"value": [1, "3.14"]}]}}
    )
    assert stream.sample("prometheus", "load")["events"][0]["value"] == 3.14
