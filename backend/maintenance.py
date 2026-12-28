"""Bounded session cleanup and checks for stalled background work."""

import asyncio
import logging
import time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .database import (
    Delivery,
    Incident,
    Login,
    ModelVersion,
    Observation,
    Project,
    ReportSchedule,
)

BATCH = 500
log = logging.getLogger(__name__)


def overdue(db, now):
    for column, grace in ((Project.next_check, 180), (Project.training_due, 300)):
        query = select(Project.id).where(column < now - grace)
        if column is Project.training_due:
            query = query.where(Project.auto_train.is_(True))
        if db.scalar(query.limit(1)) is not None:
            return True
    for deadline in (
        Project.heartbeat_due,
        Incident.escalate_at,
        Delivery.due,
        ReportSchedule.due,
        Project.purge_at,
    ):
        q = select(deadline).where(deadline < now - 180)
        if deadline is Incident.escalate_at:
            q = q.where(Incident.ended.is_(None), Incident.acknowledged.is_(None))
        if db.scalar(q.limit(1)) is not None:
            return True
    return False


def expire_sessions(engine):
    cutoff = int(time.time())
    with Session(engine) as db:
        keys = list(
            db.scalars(
                select(Login.digest)
                .where(Login.expires <= cutoff)
                .order_by(Login.expires)
                .limit(BATCH)
            )
        )
        if keys:
            db.execute(
                delete(Login).where(Login.digest.in_(keys), Login.expires <= cutoff)
            )
            db.commit()
        return len(keys)


def expire_readings(db, p, now):
    p.purge_at = now + 86400 if p.retention_days else None
    if p.retention_days:
        removed = db.execute(
            delete(Observation).where(
                Observation.project_id == p.id,
                Observation.received < now - p.retention_days * 86400,
            )
        )
        if removed.rowcount:
            db.execute(delete(ModelVersion).where(ModelVersion.project_id == p.id))
            p.queue_learning(invalidate=True)


def purge(engine):
    now = int(time.time())
    with Session(engine) as db:
        p = db.scalar(
            select(Project)
            .where(Project.purge_at <= now)
            .order_by(Project.purge_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not p:
            return False
        expire_readings(db, p, now)
        db.commit()
        return True


async def retention(engine):
    while True:
        worked = await asyncio.to_thread(purge, engine)
        await asyncio.sleep(0.3 if worked else 60)


async def cleanup(engine):
    while True:
        try:
            count = await asyncio.to_thread(expire_sessions, engine)
        except Exception:  # noqa: BLE001 - retry after a database outage
            log.error("Session cleanup failed. Retrying in five minutes.")
            count = 0
        await asyncio.sleep(1 if count == BATCH else 300)
