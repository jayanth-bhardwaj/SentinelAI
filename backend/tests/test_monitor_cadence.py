"""Run the real website alert path without sleeping between scheduled checks."""

import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import websites
from backend.database import Incident, Project
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member


@pytest.mark.parametrize("interval", [60, 120, 300, 600, 900])
def test_scheduled_failures_and_recovery(engine, interval):
    client = member()
    project = client.post("/api/projects", json={"name": "Site", "kind": "api"}).json()
    pid = project["id"]
    assert client.post(
        f"/api/projects/{pid}/operations", json={"interval": interval}
    ).is_success
    with Session(engine) as db:
        service = db.get(Project, pid)
        now = int(time.time())
        # A long break must reset the streak even for low-frequency monitors.
        websites.store_check(db, service, {"status": 503}, now - 4 * interval - 300)
        websites.store_check(db, service, {"status": 503}, now)
        assert db.scalar(select(Incident)) is None
        # Network and scheduling jitter can put checks just over one period apart.
        step = interval + 3
        websites.store_check(db, service, {"status": 503}, now + step)
        incident = db.scalar(select(Incident))
        assert incident and incident.ended is None
        websites.store_check(db, service, {"status": 200}, now + 2 * step)
        assert incident.ended is None
        websites.store_check(db, service, {"status": 200}, now + 3 * step)
        assert incident.outcome == "Recovered"
        assert incident.ended == now + 3 * step
        assert incident.evidence["healthy"]["at"] == now + 2 * step
