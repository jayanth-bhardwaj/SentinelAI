"""Check privilege boundaries, age retention, ingestion limits and administration."""

import time
from secrets import token_urlsafe

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import maintenance
from backend.database import Delivery, Login, Observation, Project, User
from backend.private_settings import secret
from backend.tests.test_api import client, member
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_operations import project, send
from backend.tests.test_response import event


def test_team_scope(engine):
    c, v = member(), member()
    root, _ = project(c)
    name = v.get("/api/me").json()["username"]
    child = c.post(
        root + "/services",
        json={"project": {"kind": "api", "name": "Child"}, "environment": "production"},
    ).json()
    route = f"/api/projects/{child['id']}"
    token = c.post(route + "/key").json()["key"]
    assert send(c, {"Authorization": "Bearer " + token}, event(1)).is_success
    url = "/api/organization"
    assert c.post(url, json={"action": "rename", "name": "Warehouse"}).is_success
    for role in ("contributor", "responder"):
        assert c.post(
            url, json={"action": "add", "name": role, "role": role}
        ).is_success
    teams = c.get(url).json()["teams"]

    def assign(i):
        return c.post(
            url,
            json={
                "action": "assign",
                "project_id": 1,
                "member_id": 2,
                "team": teams[i]["id"],
            },
        )

    assert c.post(
        root + "/access", json={"action": "invite", "username": name}
    ).is_success
    assert assign(0).status_code == 409
    assert v.post("/api/invitations/1", json={"action": "accept"}).is_success
    case = route + "/incidents/1"
    ack = {"action": "acknowledge"}
    assert v.post(case, json=ack).status_code == 404
    assert assign(0).is_success
    assert v.get(route).json()["project"]["permission"] == "contributor"
    assert v.post(case, json={"action": "note", "note": "Investigating"}).is_success
    assert v.post(case, json=ack).status_code == 404
    assert assign(1).is_success
    assert v.post(case, json=ack).is_success
    assert v.post(route + "/key").status_code == 404
    assert v.post(case + "/triage", json={"priority": "P1"}).status_code == 404
    assert c.post(url, json={"action": "remove", "team": teams[1]["id"]}).is_success
    assert v.post(case, json={"action": "note", "note": "late"}).status_code == 404
    assert c.post(
        root + "/access", json={"action": "revoke", "username": name}
    ).is_success
    assert v.get(route + "/reports").status_code == 404


def test_quota_and_health(engine, monkeypatch, tmp_path):
    c = member()
    root, h = project(c)
    admin = client()
    pw = token_urlsafe(16)
    assert admin.post(
        "/api/register", json={"username": "operator", "password": pw}
    ).is_success
    with Session(engine) as db:
        db.get(User, 2).role = "Administrator"
        db.commit()
    change = {"action": "quotas", "project_limit": 1, "ingest_limit": 1, "password": pw}
    assert admin.post("/api/admin/accounts/1", json=change).is_success
    assert (
        c.post("/api/projects", json={"name": "Blocked", "kind": "api"}).status_code
        == 409
    )
    assert (
        c.post(
            root + "/bulk-services",
            json={
                "services": [
                    {
                        "project": {"name": "Other", "kind": "api"},
                        "environment": "production",
                    }
                ]
            },
        ).status_code
        == 409
    )
    assert send(c, h, event(1), event(2)).status_code == 429
    assert not c.get(root).json()["readings"]
    assert send(c, h, event(1)).is_success
    assert send(c, h, event(1)).json()["duplicates"] == 1
    assert c.get("/api/admin/health").status_code == 403
    status = tmp_path / "status"
    status.write_text(str(int(time.time())))
    monkeypatch.setenv("SENTINEL_BACKUP_STATUS", str(status))
    assert admin.get("/api/admin/health").json()["backup"]["state"] == "Recent"
    assert admin.get(root + "/reports").status_code == 404


def test_devices_and_private_files(engine, tmp_path, monkeypatch):
    a, b, c = client(), client(), member()
    creds = {"username": "sessionuser", "password": token_urlsafe(20)}
    assert a.post("/api/register", json=creds).is_success
    assert b.post("/api/login", json=creds).is_success
    device = a.get("/api/security").json()["devices"][0]
    with Session(engine) as db:
        assert device["id"] not in list(db.scalars(select(Login.digest)))
    url = "/api/security/devices/" + device["id"] + "/revoke"
    assert c.post(url).status_code == 404 and b.post(url).status_code == 404
    assert a.post(url).is_success
    assert b.get("/api/me").status_code == 401 and a.get("/api/me").is_success
    path = tmp_path / "setting"
    path.write_text("value\n")
    monkeypatch.setenv("CHECK_FILE", str(path))
    path.chmod(0o600)
    assert secret("CHECK") == "value"
    path.chmod(0o644)
    with pytest.raises(RuntimeError):
        secret("CHECK")


def test_retention_and_retry(engine):
    c = member()
    root, h = project(c)
    assert send(c, h, event(1)).is_success
    with Session(engine) as db:
        p = db.get(Project, 1)
        p.ops = {"channels": ["email"]}
        db.scalar(select(Observation)).received = 1
        db.add(
            Delivery(
                project_id=1,
                incident_id=1,
                channel="email",
                created=1,
                status="failed",
                event="opened",
                attempts=5,
            )
        )
        db.commit()
    url = root + "/retention"
    policy = {"days": 30, "readings": 10000}
    assert c.post(url, json=policy).status_code == 409
    assert c.post(url, json={**policy, "confirm": True}).is_success
    assert not c.get(root).json()["readings"]
    assert send(c, h, event(2)).is_success
    with Session(engine) as db:
        db.scalar(select(Observation)).received = 1
        db.get(Project, 1).purge_at = 1
        db.commit()
    assert maintenance.purge(engine)
    assert not c.get(root).json()["readings"]
    payload = {"kind": "notification", "delivery_id": 1}
    assert member().post(root + "/retry", json=payload).status_code == 404
    assert c.get("/api/jobs").json()["deliveries"]
    assert c.post(root + "/retry", json=payload).is_success
    assert c.post(root + "/retry", json=payload).status_code == 409
