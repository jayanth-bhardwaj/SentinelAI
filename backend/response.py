"""Per-service response policies. Assignment never grants permission."""

import time
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select, update

from . import alerts, operations, projects
from .database import Incident, Project


class Level(projects.Payload):
    minutes: int = Field(ge=1, le=10080)
    priority: Literal["P1", "P2", "P3", "P4"]
    assignee: str = Field(default="", max_length=32)


class Policy(projects.Payload):
    revision: int = Field(default=0, ge=0)
    team: str = Field(default="", max_length=48, pattern=r"^[A-Za-z0-9_. -]*$")
    rotation: list[str] = Field(default_factory=list, max_length=20)
    start: int = Field(default=0, ge=0, le=253402300799)
    shift_hours: int = Field(default=24, ge=1, le=168)
    levels: list[Level] = Field(default_factory=list, max_length=4)
    cooldown: int = Field(default=0, ge=0, le=1440)
    failures: int = Field(default=5, ge=2, le=50)
    denials: int = Field(default=3, ge=2, le=50)
    window: int = Field(default=5, ge=1, le=60)
    login_after: int = Field(default=3, ge=2, le=50)


def roster(db, p):
    return operations.participants(db, db.get(Project, p.parent_id or p.id))


def on_call(policy, members, at):
    people = policy.get("rotation", [])
    if not people or at < policy["start"]:
        return ""
    idx = (at - policy["start"]) // (policy["shift_hours"] * 3600)
    return next(
        (
            people[(idx + j) % len(people)]
            for j in range(len(people))
            if people[(idx + j) % len(people)] in members
        ),
        "",
    )


def describe(db, user, pid):
    p = projects.owned(db, user, pid, True)
    policy = Policy.model_validate(p.response_policy or {}).model_dump()
    members = roster(db, p)
    return {
        "policy": policy,
        "members": members,
        "on_call": on_call(policy, members, int(time.time())),
    }


def configure(db, user, pid, body):
    p = projects.owned(db, user, pid, True)
    previous = p.response_policy or {}
    if body.revision != previous.get("revision", 0):
        raise HTTPException(409, "This policy changed. Reload it before saving.")
    if len(body.rotation) != len(set(body.rotation)):
        raise HTTPException(422, "Use each person only once in the rotation.")
    if body.rotation and not body.start:
        raise HTTPException(422, "Choose a rotation start.")
    members = set(roster(db, p))
    if (
        set(body.rotation) | {level.assignee for level in body.levels if level.assignee}
    ) - members:
        raise HTTPException(422, "Choose active project members.")
    if any(
        a.priority < b.priority
        for a, b in zip(body.levels, body.levels[1:], strict=False)
    ):
        raise HTTPException(422, "Escalation cannot lower urgency.")
    policy = body.model_dump()
    changed = [k for k, v in policy.items() if previous.get(k) != v and k != "revision"]
    policy["revision"] += 1
    expected = (
        Project.response_policy["revision"].as_integer() == body.revision
        if previous
        else Project.response_policy.is_(None)
    )
    changed_rows = db.execute(
        update(Project)
        .where(Project.id == pid, expected)
        .values(response_policy=policy)
        .execution_options(synchronize_session=False)
    )
    if changed_rows.rowcount != 1:
        raise HTTPException(409, "This policy changed. Reload it before saving.")
    alerts.audit(
        db, p, f"Response policy v{policy['revision']} · " + ", ".join(changed)[:76]
    )
    db.commit()
    db.expire(p, ["response_policy"])
    return {"revision": policy["revision"]}


def opened(db, p, i, now):
    cfg = p.response_policy or {}
    if not cfg:
        return
    data = dict(i.triage or {})
    data["policy_revision"] = cfg["revision"]
    if cfg["team"]:
        data["team"] = cfg["team"]
    if cfg["rotation"]:
        assignee = on_call(cfg, roster(db, p), now)
        if assignee:
            data["assignee"] = assignee
            data["initial_assignee"] = assignee
    levels = cfg["levels"]
    if levels:
        # Freeze steps for this incident. Later edits apply only to new cases.
        data["plan"] = levels
        i.escalate_at = now + levels[0]["minutes"] * 60
    if cfg["cooldown"] and i.severity == "Warning":
        previous = select(Incident.id).where(
            Incident.project_id == p.id,
            Incident.id != i.id,
            Incident.origin == i.origin,
            Incident.signal == i.signal,
            Incident.severity == "Warning",
            Incident.ended.is_not(None),
            Incident.opened >= now - cfg["cooldown"] * 60,
        )
        if i.evidence.get("subject"):
            previous = previous.where(
                Incident.evidence["subject"].as_string() == i.evidence["subject"]
            )
        if db.scalar(previous.limit(1)):
            data["suppressed"] = True
            alerts.audit(db, p, f"Suppressed repeat warning delivery #{i.id}")
    i.triage = data


def escalate(db, p, i, now):
    data = dict(i.triage or {})
    levels = data.get("plan") or [{"priority": "P1", "assignee": ""}]
    history = data.get("escalations", [])
    index = len(history)
    i.escalate_at = None
    if index >= len(levels):
        return False
    level = levels[index]
    data["priority"] = min(
        level["priority"],
        data.get("priority") or ("P1" if i.severity == "Critical" else "P4"),
    )
    if level["assignee"] and level["assignee"] in roster(db, p):
        data["assignee"] = level["assignee"]
    data["escalated"] = now
    data["escalations"] = [
        *history,
        {
            "at": now,
            "level": index + 1,
            "priority": data["priority"],
            "assignee": data.get("assignee", ""),
        },
    ]
    if index + 1 < len(levels):
        i.escalate_at = now + levels[index + 1]["minutes"] * 60
    i.triage = data
    alerts.audit(
        db, p, f"Escalated incident #{i.id} · step {index + 1} · " + data["priority"]
    )
    return True


def report(db, user, pid, iid):
    p = projects.readable(db, user, pid)
    i = db.scalar(select(Incident).filter_by(project_id=p.id, id=iid))
    if not i:
        raise HTTPException(404, "Incident not found.")
    data = dict(i.triage or {})
    data.pop("plan", None)
    timeline = [
        {
            "at": i.opened,
            "event": "Opened",
            "assignee": data.get("initial_assignee", ""),
        }
    ]
    if i.acknowledged:
        timeline.append({"at": i.acknowledged, "event": "Acknowledged"})
    timeline.extend({"event": "Note", **note} for note in i.notes)
    timeline.extend(
        {"event": "Escalated", **entry} for entry in data.get("escalations", [])
    )
    timeline.extend(
        {"event": "Case update", **entry} for entry in data.get("history", [])
    )
    if i.ended:
        timeline.append({"at": i.ended, "event": i.outcome})
    return {
        "service": p.name,
        "incident": i.id,
        "signal": i.signal,
        "origin": i.origin,
        "severity": i.severity,
        "opened": i.opened,
        "ended": i.ended,
        "outcome": i.outcome,
        "duration_seconds": i.ended - i.opened if i.ended else None,
        "hits": i.hits,
        "evidence": i.evidence,
        "review": data,
        "timeline": sorted(timeline, key=lambda e: e["at"]),
    }


def security_queue(db, user):
    from .database import visible_to

    projects.require_member(user)
    cases = db.execute(
        select(Incident, Project.parent_id, Project.name)
        .join(Project)
        .where(
            visible_to(user.id),
            Incident.ended.is_(None),
            Incident.origin.in_(["advisory", "security"]),
        )
        .order_by(Incident.opened.desc(), Incident.id.desc())
        .limit(201)
    ).all()
    result = []
    matches = {}
    for i, parent, name in cases[:200]:
        data = i.triage or {}
        subject = i.evidence.get("subject")
        item = {
            "id": i.id,
            "service": i.project_id,
            "name": name,
            "signal": i.signal,
            "severity": i.severity,
            "opened": i.opened,
            "team": data.get("team"),
            "assignee": data.get("assignee"),
            "patch": data.get("patch"),
            "due": data.get("due"),
            "related": [],
        }
        if subject:
            peers = matches.setdefault((parent or i.project_id, i.origin, subject), [])
            for peer in peers:
                if i.origin == "advisory" or abs(i.opened - peer["opened"]) <= 900:
                    item["related"].append(peer["id"])
                    peer["related"].append(i.id)
            peers.append(item)
        result.append(item)
    return {"items": result, "truncated": len(cases) > 200}
