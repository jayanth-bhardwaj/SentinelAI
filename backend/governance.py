"""An owner can delegate incident actions only through an accepted project share."""

import os
import time
from pathlib import Path
from secrets import token_hex
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import delete, func, select, update

from . import access, alerts, maintenance, projects
from .database import (
    Delivery,
    Incident,
    Login,
    Project,
    ProjectAccess,
    ReportSchedule,
    User,
)

Role = Literal["viewer", "contributor", "responder"]


class TeamChange(projects.Payload):
    action: Literal["rename", "add", "remove", "assign"]
    name: str = Field(default="", max_length=48, pattern=r"^[A-Za-z0-9 _.-]*$")
    role: Role = "viewer"
    team: str = Field(default="", max_length=32)
    project_id: int = Field(default=0, ge=0)
    member_id: int = Field(default=0, ge=0)


def directory(db, user):
    projects.require_member(user, True)
    org = user.organization or {}
    shares = db.execute(
        select(Project.id, Project.name, User.id, User.username, ProjectAccess.team)
        .select_from(ProjectAccess)
        .join(Project, Project.id == ProjectAccess.project_id)
        .join(User, User.id == ProjectAccess.user_id)
        .where(Project.owner_id == user.id, ProjectAccess.accepted.is_not(None))
        .order_by(Project.name, User.username)
    )
    return {
        "name": org.get("name", ""),
        "teams": org.get("teams", []),
        "project_limit": user.project_limit or 50,
        "ingest_limit": user.ingest_limit or 0,
        "members": [
            {
                "project_id": pid,
                "project": project,
                "member_id": uid,
                "username": name,
                "team": team,
            }
            for pid, project, uid, name, team in shares
        ],
    }


def change(db, user, body):
    db.refresh(user, with_for_update=True)
    projects.require_member(user, True)
    if user.suspended:
        raise HTTPException(403, "Account suspended.")
    org = user.organization or {}
    teams = org.get("teams", [])
    ids = {t["id"] for t in teams}
    if body.action in ("add", "rename") and not body.name:
        raise HTTPException(422, "Choose a name.")
    if body.action == "rename":
        user.organization = {**org, "name": body.name}
        action = "Renamed organization"
    elif body.action == "add":
        if len(teams) >= 25 or any(
            t["name"].casefold() == body.name.casefold() for t in teams
        ):
            raise HTTPException(
                409, "Choose a unique name. Up to 25 teams are supported."
            )
        team = {"id": token_hex(16), "name": body.name, "role": body.role}
        user.organization = {**org, "teams": [*teams, team]}
        action = f"Created {body.role} team {body.name}"
    elif body.action == "remove":
        if body.team not in ids:
            raise HTTPException(404, "No such team.")
        user.organization = {**org, "teams": [t for t in teams if t["id"] != body.team]}
        db.execute(
            update(ProjectAccess)
            .where(
                ProjectAccess.team == body.team,
                ProjectAccess.project_id.in_(
                    select(Project.id).filter_by(owner_id=user.id)
                ),
            )
            .values(team=None)
        )
        action = "Removed team " + next(
            t["name"] for t in teams if t["id"] == body.team
        )
    else:
        p = projects.owned(db, user, body.project_id, True)
        link = db.get(ProjectAccess, (p.id, body.member_id), with_for_update=True)
        if (
            p.parent_id
            or not link
            or not link.accepted
            or (body.team and body.team not in ids)
        ):
            raise HTTPException(409, "Choose an accepted member and an existing team.")
        link.team = body.team or None
        team_name = next(
            (t["name"] for t in teams if t["id"] == body.team), "read only"
        )
        action = f"Project #{p.id} · assigned user #{body.member_id} to {team_name}"
        access.record(
            db,
            body.member_id,
            f"Project #{p.id} · access updated by {user.username} · {team_name}",
        )
    access.record(db, user.id, action)
    db.commit()
    return {"ok": True}


def permission(db, user, p, lock=False):
    if user.role == "Viewer" or user.suspended:
        return "viewer"
    if user.id == p.owner_id:
        return "owner"
    query = (
        select(User.organization, ProjectAccess.team)
        .select_from(User)
        .join(ProjectAccess, ProjectAccess.project_id == (p.parent_id or p.id))
        .where(
            User.id == p.owner_id,
            User.suspended.is_(False),
            ProjectAccess.user_id == user.id,
            ProjectAccess.accepted.is_not(None),
        )
    )
    row = db.execute(query.with_for_update() if lock else query).first()
    if row and row.team:
        return next(
            (
                t["role"]
                for t in (row.organization or {}).get("teams", [])
                if t["id"] == row.team
            ),
            "viewer",
        )
    return "viewer"


def incident_action(db, user, pid, iid, body):
    p = projects.readable(db, user, pid)
    if p.owner_id == user.id:
        return alerts.update(db, projects.owned(db, user, pid, True), iid, body)
    # Lock owner before project to match team updates. Recheck membership under lock.
    db.execute(select(User.id).where(User.id == p.owner_id).with_for_update())
    db.refresh(p, with_for_update=True)
    role = permission(db, user, p, True)
    allowed = {"contributor": {"note"}, "responder": {"note", "acknowledge"}}
    if body.action not in allowed.get(role, set()):
        raise HTTPException(404, "Project not found.")
    access.record(db, user.id, f"{body.action} · incident #{iid} · project #{pid}")
    return alerts.update(db, p, iid, body, actor=user.username)


def device_name(agent):
    browser = next(
        (
            name
            for key, name in (
                ("Edg/", "Edge"),
                ("Firefox/", "Firefox"),
                ("Chrome/", "Chrome"),
                ("Safari/", "Safari"),
            )
            if key in agent
        ),
        "Client",
    )
    system = next(
        (
            name
            for key, name in (
                ("Android", "Android"),
                ("iPhone", "iOS"),
                ("iPad", "iPadOS"),
                ("Windows", "Windows"),
                ("Macintosh", "macOS"),
                ("Linux", "Linux"),
            )
            if key in agent
        ),
        "Unknown OS",
    )
    return browser + " · " + system


def revoke(db, user, current, device_id):
    projects.require_member(user)
    deleted = db.execute(
        delete(Login).where(
            Login.user_id == user.id,
            Login.digest != current,
            Login.device_id == device_id,
            Login.expires > int(time.time()),
        )
    )
    if not deleted.rowcount:
        raise HTTPException(404, "Session not found.")
    access.record(db, user.id, "Revoked device session")
    db.commit()
    return {"ok": True}


def backup_status(now, setting="SENTINEL_BACKUP_STATUS"):
    path = os.getenv(setting)
    if not path:
        return {"state": "Unconfigured"}
    try:
        with Path(path).open("r", encoding="ascii") as file:
            at = int(file.read(32))
        if not 0 < at <= now:
            raise ValueError
        return {"state": "Recent" if now - at <= 26 * 3600 else "Overdue", "at": at}
    except (OSError, ValueError):
        return {"state": "Unavailable"}


def health(db, user):
    access.require_admin(user)
    return platform_snapshot(db)


def platform_snapshot(db):
    from .observability import resources

    now = int(time.time())
    jobs = {}
    for key, column in (
        ("Website checks", Project.next_check),
        ("Training", Project.training_due),
        ("Source deadlines", Project.heartbeat_due),
        ("Escalations", Incident.escalate_at),
        ("Notifications", Delivery.due),
        ("Reports", ReportSchedule.due),
        ("Retention", Project.purge_at),
    ):
        q = select(func.count(column), func.min(column)).where(column <= now)
        if column is Project.training_due:
            q = q.where(Project.auto_train.is_(True))
        if column is Incident.escalate_at:
            q = q.where(Incident.ended.is_(None), Incident.acknowledged.is_(None))
        count, oldest = db.execute(q).one()
        jobs[key] = {"due": count, "oldest": oldest}
    return {
        "checked": now,
        "resources": resources(db, now),
        "overdue": maintenance.overdue(db, now),
        "jobs": jobs,
        "failed_deliveries": db.scalar(
            select(func.count()).select_from(Delivery).filter_by(status="failed")
        ),
        "failed_schedules": db.scalar(
            select(func.count()).select_from(ReportSchedule).filter_by(state="failed")
        ),
        "backup": backup_status(now),
        "offsite": backup_status(now, "SENTINEL_OFFSITE_STATUS"),
    }


def jobs(db, user):
    projects.require_member(user, True)
    failed = db.execute(
        select(Delivery, Project.name)
        .join(Project)
        .where(Project.owner_id == user.id, Delivery.status == "failed")
        .order_by(Delivery.id.desc())
        .limit(100)
    )
    schedules = db.execute(
        select(ReportSchedule, Project.name)
        .join(Project)
        .where(Project.owner_id == user.id, ReportSchedule.cadence != "off")
        .order_by(Project.id)
    )
    return {
        "deliveries": [
            {
                "id": d.id,
                "service": name,
                "pid": d.project_id,
                "event": d.event,
                "channel": d.channel,
                "created": d.created,
                "incident": d.incident_id,
            }
            for d, name in failed
        ],
        "schedules": [
            {
                "pid": s.project_id,
                "service": name,
                "state": s.state,
                "due": s.due,
                "cadence": s.cadence,
            }
            for s, name in schedules
        ],
    }


class Retry(projects.Payload):
    kind: Literal["notification", "report"]
    delivery_id: int = Field(default=0, ge=0)


def retry(db, user, pid, body):
    p = projects.owned(db, user, pid, True)
    now = int(time.time())
    if body.kind == "notification":
        job = db.scalar(
            select(Delivery)
            .filter_by(id=body.delivery_id, project_id=p.id, status="failed")
            .with_for_update()
        )
        if not job or job.channel not in (p.ops or {}).get("channels", []):
            raise HTTPException(
                409, "Choose a failed notification with an enabled channel."
            )
        job.status = "queued"
    else:
        job = db.scalar(
            select(ReportSchedule)
            .filter_by(project_id=p.id, state="failed")
            .with_for_update()
        )
        if not job:
            raise HTTPException(409, "Choose a failed report.")
        job.state = "retry"
    job.attempts = 0
    job.due = now
    alerts.audit(db, p, "Requeued failed " + body.kind)
    db.commit()
    return {"ok": True}
