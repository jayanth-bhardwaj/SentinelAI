"""Explicit read-only project sharing and platform account controls."""

import shutil
import time
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from . import projects
from .database import ROOT, Audit, Login, Project, ProjectAccess, User

WEEK = 7 * 86400


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class AccountChange(Input):
    password: str = Field(min_length=12, max_length=128)
    action: Literal["suspend", "reactivate", "role", "revoke", "quotas"]
    project_limit: int | None = Field(default=None, ge=1, le=50)
    ingest_limit: int | None = Field(default=None, ge=0, le=1000000)
    role: Literal["Viewer", "Member", "Analyst", "Administrator"] | None = None


class PasswordChange(Input):
    password: str = Field(min_length=12, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class Share(Input):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,32}$")
    action: Literal["invite", "revoke"]


class Reply(Input):
    action: Literal["accept", "decline", "leave"]


def record(db, uid, action):
    db.add(Audit(user_id=uid, at=int(time.time()), action=action))


def require_admin(user):
    if user.demo or user.suspended or user.role != "Administrator":
        raise HTTPException(403, "Administrator required.")


def accounts(db, user, after):
    require_admin(user)
    users = list(
        db.scalars(
            select(User)
            .where(User.id > after, User.demo.is_(False))
            .order_by(User.id)
            .limit(51)
        )
    )
    usage = shutil.disk_usage(ROOT)
    activity = db.execute(
        select(Audit, User.username)
        .join(User)
        .where(Audit.action.startswith("Admin · "))
        .order_by(Audit.id.desc())
        .limit(30)
    )
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "role": u.role,
                "project_limit": u.project_limit or 50,
                "ingest_limit": u.ingest_limit or 0,
                "suspended": u.suspended,
            }
            for u in users[:50]
        ],
        "next": users[49].id if len(users) > 50 else None,
        "activity": [{"at": a.at, "by": by, "action": a.action} for a, by in activity],
        "disk": {
            "free": usage.free,
            "total": usage.total,
            "low": usage.free < max(512 * 1024**2, usage.total / 10),
        },
    }


def change(db, actor, uid, body, verify):
    require_admin(actor)
    if uid == actor.id:
        raise HTTPException(
            409, "Use another administrator for changes to your own account."
        )
    if (body.action == "role") != (body.role is not None):
        raise HTTPException(422, "Choose a role only for a role change.")
    # Always lock the two accounts in the same order. Recheck privileges under lock.
    locked = {
        u.id: u
        for u in db.scalars(
            select(User)
            .where(User.id.in_([actor.id, uid]), User.demo.is_(False))
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    require_admin(locked[actor.id])
    verify(actor, body.password)
    target = locked.get(uid)
    if target is None:
        raise HTTPException(404, "Account not found.")
    if body.action == "quotas":
        if body.project_limit is None or body.ingest_limit is None:
            raise HTTPException(422, "Set both quotas.")
        target.project_limit = body.project_limit
        target.ingest_limit = body.ingest_limit
        action = f"Set quotas · {target.project_limit} services · {target.ingest_limit}/minute"
    elif body.action == "role":
        if target.role == body.role:
            raise HTTPException(409, "This role is already assigned.")
        action = f"Changed {target.role} to {body.role}"
        target.role = body.role
    elif body.action == "revoke":
        action = "Revoked sessions"
    else:
        suspend = body.action == "suspend"
        if target.suspended == suspend:
            raise HTTPException(409, "Account state already changed. Refresh the list.")
        target.suspended = suspend
        action = "Suspended" if suspend else "Reactivated"
    if body.action != "quotas":
        db.execute(delete(Login).where(Login.user_id == uid))
    record(db, actor.id, f"Admin · {action} · {target.username}")
    record(db, uid, f"{action} by {actor.username}")
    db.commit()
    return {"ok": True}


def members(db, user, pid):
    if projects.owned(db, user, pid, True).parent_id:
        raise HTTPException(409, "Manage access on the parent project.")
    rows = db.execute(
        select(ProjectAccess, User.username)
        .join(User)
        .where(ProjectAccess.project_id == pid)
        .order_by(User.username)
    )
    return [
        {"username": name, "accepted": a.accepted, "expires": a.invited + WEEK}
        for a, name in rows
    ]


def share(db, user, pid, body):
    if projects.owned(db, user, pid, True).parent_id:
        raise HTTPException(409, "Manage access on the parent project.")
    target = db.scalar(
        select(User).where(
            User.username == body.username.lower(),
            User.demo.is_(False),
            User.id != user.id,
        )
    )
    if not target or (target.suspended and body.action == "invite"):
        raise HTTPException(404, "Choose another registered account.")
    link = db.get(ProjectAccess, (pid, target.id))
    now = int(time.time())
    if body.action == "invite":
        if link and (link.accepted or link.invited + WEEK > now):
            raise HTTPException(409, "Already shared or invited.")
        if not link:
            if (
                db.scalar(
                    select(func.count())
                    .select_from(ProjectAccess)
                    .filter_by(project_id=pid)
                )
                >= 50
            ):
                raise HTTPException(409, "Remove an invitation or viewer first.")
            link = ProjectAccess(project_id=pid, user_id=target.id)
            db.add(link)
        link.invited = now
        action = "Invited"
    else:
        if not link:
            raise HTTPException(404, "No matching access.")
        db.delete(link)
        action = "Revoked access for"
    record(db, user.id, f"{action} {target.username} · project #{pid}")
    record(
        db, target.id, f"{action} {target.username} by {user.username} · project #{pid}"
    )
    db.commit()
    return {"ok": True}


def invitations(db, user):
    rows = db.execute(
        select(Project, User.username, ProjectAccess.invited)
        .join(ProjectAccess, ProjectAccess.project_id == Project.id)
        .join(User, Project.owner_id == User.id)
        .where(
            ProjectAccess.user_id == user.id,
            ProjectAccess.accepted.is_(None),
            ProjectAccess.invited > int(time.time()) - WEEK,
        )
        .order_by(ProjectAccess.invited.desc())
        .limit(50)
    )
    return [
        {"id": p.id, "name": p.name, "owner": name, "expires": invited + WEEK}
        for p, name, invited in rows
    ]


def reply(db, user, pid, body):
    projects.require_member(user)
    # Check the invitation before locking any project. Serialize with revoke/delete.
    query = select(ProjectAccess).filter_by(project_id=pid, user_id=user.id)
    if (
        db.scalar(
            select(Project.id)
            .where(Project.id == pid, query.exists())
            .with_for_update()
        )
        is None
    ):
        raise HTTPException(404, "Invitation unavailable.")
    link = db.scalar(query.with_for_update())
    now = int(time.time())
    if not link or (body.action == "leave") != bool(link.accepted):
        raise HTTPException(409, "Access changed. Refresh your workspace.")
    if body.action == "accept":
        if link.invited + WEEK <= now:
            raise HTTPException(409, "Invitation expired.")
        link.accepted = now
    else:
        db.delete(link)
    owner = db.scalar(select(Project.owner_id).filter_by(id=pid))
    action = {"accept": "Accepted", "decline": "Declined", "leave": "Left"}[body.action]
    for uid in (user.id, owner):
        record(db, uid, f"{action} · {user.username} · project #{pid}")
    db.commit()
    return {"ok": True}
