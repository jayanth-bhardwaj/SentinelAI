"""Workspace views. A child is an independently keyed, monitored project."""

import math
import time
from collections import Counter
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import func, or_, select

from . import alerts, business, delivery, projects
from .database import Delivery, Incident, Observation, Project, ProjectAccess, User

Environment = Literal["development", "staging", "production"]
Channel = Literal["email", "slack", "teams", "webhook"]


class Service(projects.Payload):
    environment: Environment
    project: projects.NewProject


class Options(projects.Payload):
    environment: Environment = "production"
    dependencies: list[int] = Field(default_factory=list, max_length=49)
    interval: Literal[60, 120, 300, 600, 900] = 60
    heartbeat: int = Field(default=0, ge=0, le=86400)
    watch: Literal["api", "provider", "request", "log", "metric"] = "api"
    escalation: int = Field(default=0, ge=0, le=10080)
    mute_from: int = Field(default=0, ge=0, le=253402300799)
    mute_until: int = Field(default=0, ge=0, le=253402300799)
    channels: list[Channel] = Field(default_factory=list, max_length=4)
    critical_only: bool = False
    widgets: list[Literal["requests", "errors", "latency", "security", "custom"]] = (
        Field(
            default_factory=lambda: ["requests", "errors", "latency", "security"],
            max_length=5,
        )
    )


def options(p):
    data = p.ops or {}
    return Options.model_validate(
        {k: v for k, v in data.items() if k in Options.model_fields}
    ).model_dump()


def family(db, p):
    root = p.parent_id or p.id
    return list(
        db.scalars(
            select(Project)
            .where(
                Project.owner_id == p.owner_id,
                or_(Project.id == root, Project.parent_id == root),
            )
            .order_by(Project.id)
        )
    )


def configure(db, user, pid, body):
    # One root lock serializes dependency edits, even on different children.
    current = projects.owned(db, user, pid)
    root = projects.owned(db, user, current.parent_id or pid, True)
    p = projects.owned(db, user, pid, True)
    db.refresh(p)
    group = family(db, root)
    ids = {s.id for s in group}
    data = body.model_dump()
    if not set(body.dependencies) <= ids - {pid} or len(set(body.dependencies)) != len(
        body.dependencies
    ):
        raise HTTPException(422, "Choose distinct dependencies in this project.")
    edges = {s.id: set(options(s)["dependencies"]) & ids for s in group}
    edges[pid] = set(body.dependencies)
    stack = list(edges[pid])
    visited = set()
    while stack:
        node = stack.pop()
        if node == pid:
            raise HTTPException(409, "This dependency creates a cycle.")
        if node not in visited:
            visited.add(node)
            stack.extend(edges[node])
    if body.heartbeat and (
        body.heartbeat < 30 or (body.watch == "provider" and not p.connector)
    ):
        raise HTTPException(422, "Choose a reporting source and at least 30 seconds.")
    if len(set(body.channels)) != len(body.channels) or not set(body.channels) <= set(
        delivery.available(user.id)
    ):
        raise HTTPException(422, "Choose configured notification channels.")
    if len(set(body.widgets)) != len(body.widgets):
        raise HTTPException(422, "Choose distinct widgets.")
    if body.mute_from and body.mute_from >= body.mute_until:
        raise HTTPException(422, "Maintenance must end after its start.")
    old = options(p)
    now = int(time.time())
    if (old["heartbeat"], old["watch"]) != (body.heartbeat, body.watch):
        p.heartbeat_due = now + body.heartbeat if body.heartbeat else None
        delivery.close_gap(db, p, now, "Monitoring policy changed", None)
    if p.website and p.next_check and old["interval"] != body.interval:
        p.next_check = now + body.interval
    if old["escalation"] != body.escalation:
        for i in db.scalars(
            select(Incident).filter_by(project_id=pid, ended=None, acknowledged=None)
        ):
            if not (i.triage or {}).get("escalated") and not (i.triage or {}).get(
                "plan"
            ):
                i.escalate_at = (
                    i.opened + body.escalation * 60 if body.escalation else None
                )
    p.ops = data
    alerts.audit(db, p, "Updated service settings")
    db.commit()
    return data


def participants(db, root):
    people = list(
        db.scalars(
            select(User.username)
            .where(
                User.suspended.is_(False),
                or_(
                    User.id == root.owner_id,
                    User.id.in_(
                        select(ProjectAccess.user_id).where(
                            ProjectAccess.project_id == root.id,
                            ProjectAccess.accepted.is_not(None),
                        )
                    ),
                ),
            )
            .order_by(User.username)
        )
    )
    return people


def reporting_state(s, last, now, monitor_open):
    cfg = options(s)
    state = "Waiting"
    if last:
        state = (
            "Historical"
            if last.origin == "file" or last.origin.endswith("-log")
            else "Reporting"
        )
        if (
            state == "Reporting"
            and last.origin != "github"
            and now - last.received
            > (
                cfg["interval"] * 2 + 5
                if last.origin == "website"
                else 900
                if last.origin in ("aws", "azure", "rds")
                else 300
            )
        ):
            state = "Stale"
    if s.website and not s.next_check:
        state = "Paused"
    if s.website and s.next_check and s.next_check < now - 180:
        state = "Overdue"
    if (s.heartbeat_due and s.heartbeat_due <= now) or monitor_open:
        state = "Overdue"
    return state


def summary(db, user, pid):
    p = projects.readable(db, user, pid)
    group = family(db, p)
    services = {s.id: s for s in group}
    root = services.get(p.parent_id or pid)
    if not root:
        raise HTTPException(404, "Project unavailable.")
    now = int(time.time())
    rows = (
        select(Observation.project_id, func.max(Observation.id))
        .where(Observation.project_id.in_(services.keys()))
        .group_by(Observation.project_id)
    )
    newest = rows.subquery()
    latest = {
        o.project_id: o
        for o in db.scalars(
            select(Observation).where(Observation.id.in_(select(newest.c[1])))
        )
    }
    cases = list(
        db.scalars(
            select(Incident)
            .where(Incident.project_id.in_(services.keys()), Incident.ended.is_(None))
            .order_by(Incident.id.desc())
        )
    )
    closed = list(
        db.scalars(
            select(Incident)
            .where(
                Incident.project_id.in_(services.keys()), Incident.ended.is_not(None)
            )
            .order_by(Incident.ended.desc())
            .limit(50)
        )
    )
    nodes = []
    for s in group:
        last = latest.get(s.id)
        cfg = options(s)
        opened = [i for i in cases if i.project_id == s.id]
        reporting = state = reporting_state(
            s, last, now, any(i.origin == "monitor" for i in opened)
        )
        if opened:
            state = "Incident"
        nodes.append(
            {
                **projects.describe(s, user.id),
                "last": last.received if last else None,
                "state": state,
                "reporting": reporting,
                "active": len(opened),
                "dependencies": [x for x in cfg["dependencies"] if x in services],
            }
        )

    def card(i):
        return {
            "id": i.id,
            "service": i.project_id,
            "signal": i.signal,
            "opened": i.opened,
            "ended": i.ended,
            "status": i.outcome or ("Acknowledged" if i.acknowledged else "Open"),
            "severity": i.severity,
            "triage": {k: v for k, v in (i.triage or {}).items() if k != "plan"},
            "reason": i.evidence.get("reason"),
            "advisory": i.evidence.get("advisory"),
            "subject": i.evidence.get("subject"),
            "origin": i.origin,
            "hits": i.hits,
            "escalate_at": i.escalate_at,
        }

    owner = user.id == p.owner_id
    deliveries = (
        list(
            db.scalars(
                select(Delivery)
                .filter_by(project_id=pid)
                .order_by(Delivery.id.desc())
                .limit(20)
            )
        )
        if owner
        else []
    )
    cfg = options(p)
    cfg["dependencies"] = [v for v in cfg["dependencies"] if v in services]
    cfg["channels"] = [
        k for k in cfg["channels"] if owner and k in delivery.available(user.id)
    ]
    return {
        "root": root.id,
        "services": nodes,
        "cases": [card(i) for i in cases + closed],
        "settings": cfg,
        "members": participants(db, root) if owner else [],
        "available": delivery.available(user.id) if owner else [],
        "deliveries": [
            {
                "id": v.id,
                "case": v.incident_id,
                "channel": v.channel,
                "event": v.event,
                "status": v.status,
                "created": v.created,
            }
            for v in deliveries
        ],
        "now": now,
    }


def explore(
    db,
    user,
    pid,
    start,
    end,
    before,
    origin,
    trace,
    route,
    all_services,
    transaction="",
):
    p = projects.readable(db, user, pid)
    ids = [s.id for s in family(db, p)] if all_services else [p.id]
    if start > end:
        raise HTTPException(422, "Invalid time range.")
    at = func.coalesce(Observation.observed, Observation.received)
    q = select(Observation).where(
        Observation.project_id.in_(ids), at.between(start, end)
    )
    if origin:
        q = q.where(Observation.origin == origin)
    if trace:
        q = q.where(Observation.trace_id == trace)
    if route:
        q = q.where(Observation.metrics["route"].as_string() == route)
    if transaction:
        q = q.where(
            Observation.origin == "business",
            Observation.metrics["transaction"].as_string() == transaction,
        )
    if before:
        q = q.where(Observation.id < before)
    entries = list(db.scalars(q.order_by(Observation.id.desc()).limit(201)))

    def event(o):
        return {
            "id": o.id,
            "service": o.project_id,
            "origin": o.origin,
            "received": o.received,
            "timestamp": o.observed,
            **o.metrics,
        }

    return {
        "rows": [event(o) for o in entries[:200]],
        "next": entries[199].id if len(entries) > 200 else None,
    }


def window(db, user, pid, minutes):
    projects.readable(db, user, pid)
    now = int(time.time())
    records = list(
        db.execute(
            select(Observation.origin, Observation.metrics, Observation.received)
            .where(
                Observation.project_id == pid,
                Observation.received.between(now - minutes * 60, now),
            )
            .order_by(Observation.id.desc())
            .limit(10001)
        )
    )
    # Retention may contain fewer samples than the requested interval.
    truncated = len(records) > 10000
    records = records[:10000]
    requests = [m for o, m, _ in records if o == "request"]
    durations = sorted(m["latency_ms"] for m in requests)
    stats = {}
    for m in requests:
        row = stats.setdefault(m["route"], {"requests": 0, "errors": 0, "total": 0})
        row["requests"] += 1
        row["errors"] += int(business.failed(m))
        row["total"] += m["latency_ms"]
    security = [m for o, m, _ in records if o == "security"]
    custom = next((m["value"] for o, m, _ in records if "value" in m), None)
    return {
        "count": len(records),
        "requests": len(requests),
        "truncated": truncated,
        "outcomes": dict(Counter(business.classification(m) for m in requests)),
        "business": dict(Counter(m["stage"] for o, m, _ in records if o == "business")),
        "per_minute": round(len(requests) / minutes, 2),
        "errors": sum(r["errors"] for r in stats.values()),
        "latency": durations[math.ceil(0.95 * len(durations)) - 1]
        if durations
        else None,
        "routes": [
            {
                "route": k,
                "requests": v["requests"],
                "errors": v["errors"],
                "mean": round(v["total"] / v["requests"], 2),
            }
            for k, v in sorted(stats.items(), key=lambda x: -x[1]["requests"])[:30]
        ],
        "security": len(security),
        "custom": custom,
        "logs": sum(o == "log" for o, _, _ in records),
        "rejections": sum(
            m["event"] in ("access_denied", "auth_failure") for m in security
        ),
        "minutes": minutes,
    }


class Triage(projects.Payload):
    priority: Literal["P1", "P2", "P3", "P4"]
    assignee: str = Field(default="", max_length=32)
    group: str = Field(default="", max_length=48, pattern=r"^[A-Za-z0-9_ .-]*$")
    cause: str = Field(default="", max_length=500)
    resolution: str = Field(default="", max_length=500)
    patch: Literal["review", "scheduled", "applied", "verified", "deferred"] | None = (
        None
    )
    close: bool = False
    due: int | None = Field(default=None, ge=0, le=253402300799)
    verification: str | None = Field(default=None, max_length=500)


def triage(db, user, pid, iid, body):
    p = projects.owned(db, user, pid, True)
    root = db.get(Project, p.parent_id or pid)
    i = db.scalar(select(Incident).filter_by(project_id=pid, id=iid).with_for_update())
    if not i:
        raise HTTPException(404, "Incident not found.")
    if body.assignee and body.assignee not in participants(db, root):
        raise HTTPException(422, "Assign to the owner or an active project member.")
    if body.patch is not None and i.origin != "advisory":
        raise HTTPException(422, "No advisory on this case.")
    if (
        i.ended
        and i.origin == "advisory"
        and body.patch != (i.triage or {}).get("patch")
    ):
        raise HTTPException(409, "Patch status is locked on a closed case.")
    if body.close and (
        i.ended or not body.resolution or i.origin not in {"security", "advisory"}
    ):
        raise HTTPException(
            409, "Only open security cases with a resolution can be closed here."
        )
    if (
        body.close
        and i.origin == "advisory"
        and body.patch not in {"verified", "deferred"}
    ):
        raise HTTPException(
            422, "Record verification or document a deferral before closing."
        )
    if (body.due or body.verification) and i.origin != "advisory":
        raise HTTPException(422, "Remediation fields require an advisory.")
    old = i.triage or {}
    now = int(time.time())
    data = body.model_dump(exclude={"close"})
    for k in ("due", "verification"):
        if data[k] is None:
            data.pop(k)
    if (
        i.ended
        and i.origin == "advisory"
        and any(k in data and data[k] != old.get(k) for k in ("due", "verification"))
    ):
        raise HTTPException(409, "Remediation fields are locked on closed cases.")
    changed = [k for k in data if old.get(k) != data[k]]
    activity = {
        "at": now,
        "by": user.username,
        "fields": changed,
        "priority": body.priority,
        "assignee": body.assignee,
        "patch": body.patch,
        "closed": body.close,
    }
    i.triage = {**old, **data, "history": [*old.get("history", []), activity][-30:]}
    if body.close:
        i.ended = now
        i.outcome = "Resolved"
        i.unread = False
        delivery.notify(db, p, i, "resolved")
    alerts.audit(
        db,
        p,
        f"{'Resolved' if body.close else 'Updated'} case #{iid} · {body.priority}",
    )
    db.commit()
    return {"ok": True}


def posture(db, user, pid):
    """Describe report coverage and review work, never infer safety from silence."""
    group = family(db, projects.readable(db, user, pid))
    ids = [s.id for s in group]
    now = int(time.time())
    since = now - 86400
    security = Observation.metrics["event"].as_string()
    counts = db.execute(
        select(
            Observation.project_id,
            security,
            func.count(),
            func.max(Observation.received),
        )
        .where(
            Observation.project_id.in_(ids),
            Observation.origin.in_(["security", "advisory"]),
            Observation.received >= since,
        )
        .group_by(Observation.project_id, security)
    )
    services = {
        s.id: {
            "id": s.id,
            "service": s.name,
            "environment": options(s)["environment"],
            "counts": {},
            "last": None,
            "active": 0,
            "critical": 0,
            "unassigned": 0,
        }
        for s in group
    }
    for service, key, count, last in counts:
        item = services[service]
        item["counts"][key or "advisory"] = count
        item["last"] = max(item["last"] or 0, last)
    cases = list(
        db.scalars(
            select(Incident).where(
                Incident.project_id.in_(ids),
                Incident.origin.in_(["advisory", "security"]),
                Incident.ended.is_(None),
            )
        )
    )
    for i in cases:
        item = services[i.project_id]
        item["active"] += 1
        item["critical"] += int(i.severity == "Critical")
        item["unassigned"] += int(not (i.triage or {}).get("assignee"))
    return {
        "from": since,
        "through": now,
        "services": list(services.values()),
        "open_cases": [
            {
                "id": i.id,
                "service": i.project_id,
                "signal": i.signal,
                "severity": i.severity,
                "priority": (i.triage or {}).get("priority"),
                "opened": i.opened,
                "patch": (i.triage or {}).get("patch"),
                "advisory": i.evidence.get("advisory"),
            }
            for i in cases
        ],
    }
