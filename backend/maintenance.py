"""Bounded session cleanup and checks for stalled background work."""

import asyncio
import logging
import time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .database import Delivery, Incident, Login, Project, ReportSchedule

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


async def cleanup(engine):
    while True:
        try:
            count = await asyncio.to_thread(expire_sessions, engine)
        except Exception:  # noqa: BLE001 - retry after a database outage
            log.error("Session cleanup failed. Retrying in five minutes.")
            count = 0
        await asyncio.sleep(1 if count == BATCH else 300)
