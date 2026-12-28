"""Regression checks for unattended service recovery."""

import asyncio
import time

import pytest
from sqlalchemy.orm import Session

from backend import websites
from backend.database import Delivery, Incident, Project
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member
from backend.tests.test_operations import project


def test_queues_affect_readiness_only(engine):
    c = member()
    project(c)
    overdue = int(time.time()) - 181
    with Session(engine) as db:
        p = db.get(Project, 1)
        case = Incident(
            project_id=1,
            origin="monitor",
            signal="silence",
            opened=overdue,
            severity="Warning",
            hits=1,
            evidence={},
        )
        job = Delivery(
            project_id=1,
            incident_id=1,
            channel="email",
            event="opened",
            created=overdue,
        )
        db.add_all([case, job])
        for obj, field in [(p, "heartbeat_due"), (case, "escalate_at"), (job, "due")]:
            setattr(obj, field, overdue)
            db.commit()
            assert c.get("/api/ready").status_code == 503
            assert c.get("/api/health").is_success
            setattr(obj, field, None)
            db.commit()
            assert c.get("/api/ready").is_success


def test_supervisor_respects_shutdown(monkeypatch, caplog):
    calls = []

    async def wait(n):
        calls.append(n)

    async def loop():
        if not calls:
            raise ValueError("private detail")
        raise asyncio.CancelledError

    monkeypatch.setattr(websites.asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(websites.supervise("example", loop))
    assert calls == [5] and "private detail" not in caplog.text
