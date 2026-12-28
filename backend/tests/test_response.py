"""Service policy, human review, escalation and cross-service access."""

import json
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import delivery
from backend.database import Delivery, Incident
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member
from backend.tests.test_operations import project, send


def event(n, action="privilege_change"):
    return {
        "kind": "security",
        "event_id": str(n),
        "event": action,
        "timestamp": int(time.time()),
        "actor": "alias",
    }


def test_rotation_and_escalation(engine):
    owner = member()
    viewer = member()
    path, h = project(owner)
    user = owner.get("/api/me").json()["username"]
    other = viewer.get("/api/me").json()["username"]
    route = path + "/response-policy"
    policy = {
        "team": "Platform",
        "start": int(time.time()) - 30,
        "rotation": [other, user],
        "levels": [
            {"minutes": 1, "priority": "P2", "assignee": user},
            {"minutes": 3, "priority": "P1"},
        ],
        "denials": 2,
    }
    assert owner.post(route, json=policy).status_code == 422
    assert owner.post(
        path + "/access", json={"action": "invite", "username": other}
    ).is_success
    assert viewer.post("/api/invitations/1", json={"action": "accept"}).is_success
    assert owner.post(route, json=policy).is_success
    assert owner.post(route, json=policy).status_code == 409
    assert viewer.get(route).status_code == 404
    assert owner.get(route).json()["on_call"] == other
    assert send(
        owner, h, event(1, "access_denied"), event(2, "access_denied")
    ).is_success
    incident = path + "/incidents/1"
    case = viewer.get(path + "/operations").json()["cases"][0]
    assert case["triage"]["assignee"] == other and "plan" not in case["triage"]
    assert (
        owner.post(incident, json={"action": "dismiss", "note": "bypass"}).status_code
        == 409
    )
    assert owner.post(route, json={"revision": 1}).is_success
    for step in [1, 2]:
        with Session(engine) as db:
            i = db.get(Incident, 1)
            assert i.escalate_at
            i.escalate_at = 1
            db.commit()
        delivery.sweep(engine)
        report = viewer.get(incident + "/report").json()
        assert report["review"]["priority"] == ("P2" if step == 1 else "P1")
        assert report["review"]["assignee"] == user
        assert len(report["review"]["escalations"]) == step
    assert owner.post(
        incident + "/triage",
        json={"priority": "P1", "resolution": "verified", "close": True},
    ).is_success
    assert (
        viewer.get(incident + "/report").json()["timeline"][-1]["event"] == "Resolved"
    )
    assert owner.post(
        path + "/access", json={"action": "revoke", "username": other}
    ).is_success
    assert viewer.get(incident + "/report").status_code == 404


def test_correlation_and_cooldown(engine, monkeypatch):
    c = member()
    path, h = project(c)
    monkeypatch.setenv(
        "SENTINEL_DESTINATIONS",
        json.dumps({"1": {"webhook": "https://invalid.example/notify"}}),
    )
    assert c.post(path + "/operations", json={"channels": ["webhook"]}).is_success
    assert c.post(path + "/response-policy", json={"cooldown": 10}).is_success
    assert send(c, h, event(1)).is_success
    assert c.post(
        path + "/incidents/1/triage",
        json={"priority": "P2", "resolution": "approved", "close": True},
    ).is_success
    assert send(c, h, event(2)).is_success
    with Session(engine) as db:
        assert db.get(Incident, 2).triage["suppressed"]
        assert not db.scalar(select(Delivery).filter_by(incident_id=2))
    child = c.post(
        path + "/services",
        json={"environment": "production", "project": {"kind": "api", "name": "Child"}},
    ).json()
    token = c.post("/api/projects/" + str(child["id"]) + "/key").json()["key"]
    assert send(
        c, {"Authorization": "Bearer " + token}, event(3, "policy_violation")
    ).is_success
    queue = c.get("/api/dashboard/security").json()["items"]
    assert queue[0]["related"] == [2] and queue[1]["related"] == [3]
    assert not member().get("/api/dashboard/security").json()["items"]
