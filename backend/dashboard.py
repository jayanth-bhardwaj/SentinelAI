"""Account dashboard. Aggregate on the server without transferring event bodies."""

import time

from sqlalchemy import case, func, select

from . import operations, projects
from .database import Incident, Observation, Project, visible_to


def read(db, user, minutes):
    projects.require_member(user)
    end = int(time.time()) + 1
    step = minutes * 60 // 12
    start = end - step * 24
    result = {"at": end - 1, "minutes": minutes, "services": []}
    group = {
        p.id: p
        for p in db.scalars(
            select(Project).where(visible_to(user.id)).order_by(Project.id)
        )
    }
    if not group:
        return result
    ids = list(group)
    latest = {
        row.project_id: row
        for row in db.execute(
            select(
                Observation.project_id, Observation.received, Observation.origin
            ).where(
                Observation.id.in_(
                    select(func.max(Observation.id))
                    .where(Observation.project_id.in_(ids))
                    .group_by(Observation.project_id)
                )
            )
        )
    }
    cases = {
        row.pid: row
        for row in db.execute(
            select(
                Incident.project_id.label("pid"),
                func.count().label("active"),
                func.sum(case((Incident.severity == "Critical", 1), else_=0)).label(
                    "critical"
                ),
                func.sum(
                    case((Incident.origin.in_(["security", "advisory"]), 1), else_=0)
                ).label("security"),
                func.max(case((Incident.origin == "monitor", 1), else_=0)).label(
                    "missing"
                ),
            )
            .where(Incident.project_id.in_(ids), Incident.ended.is_(None))
            .group_by(Incident.project_id)
        )
    }
    buckets = {
        pid: {"events": [0] * 24, "requests": [0] * 24, "signals": [0] * 24}
        for pid in ids
    }
    slot = ((Observation.received - start) // step).label("slot")
    for pid, index, count, requests, security in db.execute(
        select(
            Observation.project_id,
            slot,
            func.count(),
            func.sum(case((Observation.origin == "request", 1), else_=0)),
            func.sum(
                case((Observation.origin.in_(["security", "advisory"]), 1), else_=0)
            ),
        )
        .where(
            Observation.project_id.in_(ids),
            Observation.received.between(start, end - 1),
        )
        .group_by(Observation.project_id, slot)
    ):
        for name, val in zip(
            ("events", "requests", "signals"), (count, requests, security), strict=True
        ):
            buckets[pid][name][int(index)] = int(val)
    for pid, p in group.items():
        last, active = latest.get(pid), cases.get(pid)
        state = operations.reporting_state(p, last, end - 1, active and active.missing)
        if state in {"Overdue", "Paused", "Stale"}:
            health = "Disconnected"
        elif active:
            health = "Degraded"
        elif state == "Reporting":
            health = "Reporting"
        else:
            health = "Unavailable"
        result["services"].append(
            {
                **projects.describe(p, user.id),
                **buckets[pid],
                "state": state,
                "health": health,
                "last": last.received if last else None,
                "source": last.origin if last else None,
                "active": active.active if active else 0,
                "critical": int(active.critical) if active else 0,
                "security": int(active.security) if active else 0,
                "dependencies": [
                    v
                    for v in operations.options(p)["dependencies"]
                    if v in group and (group[v].parent_id or v) == (p.parent_id or pid)
                ],
                "collector": p.collector if user.id == p.owner_id else None,
            }
        )
    return result
