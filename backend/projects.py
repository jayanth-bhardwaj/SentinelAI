"""User-owned projects. Never fetch a URL or store raw files, log text or source code."""

import json
import time
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from .database import Audit, Observation, Project


class Payload(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False
    )


class Reading(Payload):
    timestamp: int | None = Field(default=None, ge=0, le=253402300799)
    status: int | None = Field(default=None, ge=100, le=599)
    latency_ms: float | None = Field(default=None, ge=0, le=86400000)
    cpu_pct: float | None = Field(default=None, ge=0, le=100)
    memory_pct: float | None = Field(default=None, ge=0, le=100)
    level: Literal["ok", "info", "warning", "error", "critical"] | None = None
    value: float | None = Field(default=None, ge=-1e15, le=1e15)

    @model_validator(mode="after")
    def signals(self):
        if not self.model_dump(exclude={"timestamp", "event_id"}, exclude_none=True):
            raise ValueError("Missing measurement")
        if self.timestamp is not None and self.timestamp > time.time() + 300:
            raise ValueError("Future timestamp")
        return self


class Batch(Payload):
    records: list[Reading] = Field(min_length=1, max_length=1000)


class NewProject(Payload):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1F]+$")
    description: str = Field(default="", max_length=400)
    kind: Literal["api", "server", "delivery", "logs", "other"]
    metric_name: str = Field(default="Value", min_length=1, max_length=48)
    records: list[Reading] = Field(default_factory=list, max_length=1000)


class Event(Reading):
    event_id: str = Field(min_length=1, max_length=96)


def require_member(user, write=False):
    if user.demo or (write and user.role not in {"Member", "Administrator", "Analyst"}):
        raise HTTPException(403, "A registered project owner is required.")


def owned(db, user, pid, write=False):
    require_member(user, write)
    q = select(Project).filter_by(id=pid, owner_id=user.id)
    project = db.scalar(q.with_for_update() if write else q)
    if not project:
        raise HTTPException(404, "Project not found.")
    return project


def describe(p):
    return {
        "id": p.id,
        "name": p.name,
        "kind": p.kind,
        "description": p.description,
        "metric_name": p.metric_name,
        "key_active": p.key_digest is not None,
        "created_at": p.created_at,
    }


def list_projects(db, user):
    require_member(user)
    return [
        describe(p)
        for p in db.scalars(
            select(Project).filter_by(owner_id=user.id).order_by(Project.id.desc())
        )
    ]


def history(db, user, pid):
    project = owned(db, user, pid)
    entries = db.scalars(
        select(Observation)
        .filter_by(project_id=pid)
        .order_by(Observation.id.desc())
        .limit(1000)
    )
    return {
        "project": describe(project),
        "readings": [
            {
                "id": r.id,
                "origin": r.origin,
                "received": r.received,
                "timestamp": r.observed,
                **r.metrics,
            }
            for r in entries
        ],
        "now": int(time.time()),
    }


def record(db, p, action):
    db.add(
        Audit(
            user_id=p.owner_id,
            at=int(time.time()),
            action=f"{action} · Project #{p.id}",
        )
    )


def fingerprint(data):
    return sha256(data.encode()).hexdigest()


def save_readings(db, p, rows, origin):
    # Import identity uses normalized content plus occurrence so repeated identical
    # lines in a file count, but re-importing the same batch is idempotent.
    at = int(time.time())
    pending = {}
    content = fingerprint(
        json.dumps([row.model_dump(exclude_none=True) for row in rows], sort_keys=True)
    )
    for i, row in enumerate(rows):
        if origin == "api":
            key = fingerprint("api:" + row.event_id)
            observed = row.timestamp if row.timestamp is not None else at
        else:
            key = fingerprint(f"file:{content}:{i}")
            observed = row.timestamp
        pending[key] = Observation(
            project_id=p.id,
            event_key=key,
            received=at,
            observed=observed,
            origin=origin,
            metrics=row.model_dump(
                exclude_none=True, exclude={"timestamp", "event_id"}
            ),
        )
    keys = list(pending)
    for start in range(0, len(keys), 400):
        existing = db.scalars(
            select(Observation.event_key).where(
                Observation.project_id == p.id,
                Observation.event_key.in_(keys[start : start + 400]),
            )
        )
        for key in existing:
            pending.pop(key, None)
    if pending:
        db.add_all(pending.values())
        if origin == "file":
            record(db, p, f"Imported {len(pending)} readings")
        db.flush()
        # Bound storage per project. The overview presents the last 1,000 arrivals.
        cutoff = db.scalar(
            select(Observation.id)
            .filter_by(project_id=p.id)
            .order_by(Observation.id.desc())
            .offset(9999)
            .limit(1)
        )
        if cutoff:
            db.execute(
                delete(Observation).where(
                    Observation.project_id == p.id, Observation.id < cutoff
                )
            )
    return {"accepted": len(pending), "duplicates": len(rows) - len(pending)}


def create(db, user, body):
    require_member(user, True)
    if (
        db.scalar(select(func.count()).select_from(Project).filter_by(owner_id=user.id))
        >= 50
    ):
        raise HTTPException(409, "This workspace already has 50 projects.")
    p = Project(
        owner_id=user.id,
        created_at=int(time.time()),
        **body.model_dump(exclude={"records"}),
    )
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Choose a different project name.") from None
    record(db, p, "Created")
    if body.records:
        save_readings(db, p, body.records, "file")
    db.commit()
    return describe(p)


def remove(db, user, pid):
    p = owned(db, user, pid, True)
    record(db, p, "Deleted")
    # Keep deletion atomic even on SQLite installations without FK enforcement.
    db.execute(delete(Observation).where(Observation.project_id == pid))
    db.delete(p)
    db.commit()


def change_key(db, user, pid, enable):
    p = owned(db, user, pid, True)
    token = "sai_" + token_urlsafe(32) if enable else None
    p.key_digest = fingerprint(token) if token else None
    record(db, p, "Issued replacement ingest key" if token else "Revoked ingest key")
    db.commit()
    return {"key": token}


def ingest(db, authorization, event):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.startswith("sai_"):
        raise HTTPException(401, "A project ingest key is required.")
    p = db.scalar(
        select(Project).filter_by(key_digest=fingerprint(token)).with_for_update()
    )
    if not p:
        raise HTTPException(401, "Invalid project ingest key.")
    result = save_readings(db, p, [event], "api")
    db.commit()
    return result
