"""Dashboard time boundaries and workspace visibility."""

import time

from sqlalchemy.orm import Session

from backend.database import Observation
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member
from backend.tests.test_operations import project


def test_service_windows(engine):
    owner, other = member(), member()
    path, h = project(owner)
    assert owner.post(
        path + "/services",
        json={"environment": "staging", "project": {"name": "DB", "kind": "server"}},
    ).is_success
    assert owner.post(path + "/operations", json={"dependencies": [2]}).is_success
    assert not other.get("/api/dashboard").json()["services"]
    now = int(time.time())
    with Session(engine) as db:
        for i, age in enumerate([30, 300, 3650, 9000]):
            db.add(
                Observation(
                    received=now - age,
                    project_id=1,
                    event_key=str(i),
                    origin="request",
                    metrics={},
                )
            )
        db.commit()
    services = owner.get("/api/dashboard?minutes=60").json()["services"]
    a, b = services
    assert sum(a["requests"][:12]) == 1 and sum(a["events"][12:]) == 2
    assert a["dependencies"] == [2] and b["health"] == "Unavailable"
    assert owner.get("/api/dashboard?minutes=0").status_code == 422
    assert owner.post(
        path + "/access",
        json={"action": "invite", "username": other.get("/api/me").json()["username"]},
    ).is_success
    assert other.post("/api/invitations/1", json={"action": "accept"}).is_success
    assert all(s["shared"] for s in other.get("/api/dashboard").json()["services"])
    assert owner.post(
        "/api/ingest",
        headers=h,
        json={
            "events": [
                {
                    "kind": "security",
                    "event": "policy_violation",
                    "actor": "alias",
                    "event_id": "a",
                    "timestamp": now,
                }
            ]
        },
    ).is_success
    row = other.get("/api/dashboard").json()["services"][0]
    assert (
        row["health"] == "Degraded"
        and row["security"] == 1
        and sum(row["signals"]) == 1
    )
    assert row["collector"] is None
