"""User-owned projects. Never store raw files, log text or source code."""

import json
import re
import time
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from . import alerts, websites
from .alerts import audit as record
from .database import (
    Delivery,
    Incident,
    ModelVersion,
    Observation,
    Project,
    ProjectAccess,
    ReportSchedule,
    User,
    visible_to,
)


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
    db_pct: float | None = Field(default=None, ge=0, le=100)
    category: (
        Literal[
            "timeout",
            "database",
            "access",
            "availability",
            "capacity",
            "exception",
            "connection",
        ]
        | None
    ) = None
    disk_pct: float | None = Field(default=None, ge=0, le=100)
    net_rx_bytes_s: float | None = Field(default=None, ge=0, le=1e15)
    net_tx_bytes_s: float | None = Field(default=None, ge=0, le=1e15)
    value: float | None = Field(default=None, ge=-1e15, le=1e15)

    @model_validator(mode="after")
    def signals(self):
        if not self.model_dump(
            exclude={"timestamp", "event_id", "category"}, exclude_none=True
        ):
            raise ValueError("Missing measurement")
        if self.timestamp is not None and self.timestamp > time.time() + 300:
            raise ValueError("Future timestamp")
        return self


class Batch(Payload):
    records: list[Reading] = Field(min_length=1, max_length=1000)


class Website(Payload):
    url: str = Field(min_length=1, max_length=512)
    authorized: bool

    def verify(self):
        if not self.authorized:
            raise HTTPException(422, "Confirm your permission to monitor this site.")
        return websites.verify(self.url)


class Monitor(Payload):
    action: Literal["connect", "pause", "resume", "check"]
    website: Website | None = None


class Connector(Payload):
    provider: Literal["github", "aws", "docker", "mysql", "pgsql", "azure", "rds"]
    target: str = Field(min_length=1, max_length=140)

    @model_validator(mode="after")
    def validate_target(self):
        patterns = {
            "github": r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}",
            "aws": r"[a-z]{2}(?:-[a-z]+)+-[0-9]:i-(?:[a-f0-9]{8}|[a-f0-9]{17})",
            "mysql": r"[A-Za-z][A-Za-z0-9_-]{0,47}",
            "pgsql": r"[A-Za-z][A-Za-z0-9_-]{0,47}",
            "azure": r"[A-Za-z0-9][A-Za-z0-9_.-]{0,89}:[A-Za-z0-9][A-Za-z0-9_-]{0,48}",
            "rds": r"[a-z]{2}(?:-[a-z]+)+-[0-9]:[a-zA-Z][a-zA-Z0-9-]{0,62}",
            "docker": r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}",
        }
        if not re.fullmatch(
            patterns[self.provider], self.target
        ) or self.target.endswith(("/.", "/..")):
            raise ValueError("Invalid resource name")
        if self.provider == "github":
            self.target = self.target.lower()
        return self


class NewProject(Payload):
    connector: Connector | None = None
    website: Website | None = None
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1F]+$")
    description: str = Field(default="", max_length=400)
    kind: Literal["api", "server", "delivery", "logs", "other"]
    metric_name: str = Field(default="Value", min_length=1, max_length=48)
    records: list[Reading] = Field(default_factory=list, max_length=1000)


class Event(Reading):
    event_id: str = Field(min_length=1, max_length=96)


class Report(Connector):
    records: list[Event] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def valid_records(self):
        for row in self.records:
            if row.timestamp is None:
                raise ValueError("Missing event time")
            names = row.model_fields_set - {"event_id", "timestamp"}
            if self.provider == "github":
                valid = (
                    names in ({"level"}, {"level", "value"})
                    and row.level in ("ok", "error")
                    and (row.value is None or row.value >= 0)
                    and re.fullmatch(r"run-[0-9]+-[0-9]+", row.event_id)
                )
            elif self.provider in {"mysql", "pgsql"}:
                valid = row.event_id == f"db-{row.timestamp}" and (
                    (names == {"level"} and row.level == "error")
                    or (
                        names == {"level", "db_pct", "latency_ms"}
                        and row.level == "ok"
                        and row.db_pct is not None
                        and row.latency_ms is not None
                    )
                )
            elif self.provider in {"aws", "azure", "rds"}:
                valid = (
                    names == {"cpu_pct"}
                    and row.cpu_pct is not None
                    and row.event_id == f"cpu-{row.timestamp}"
                )
            else:
                valid = (
                    row.event_id == f"stats-{row.timestamp}"
                    and row.level in ("ok", "error", "warning")
                    and (
                        (names == {"level"} and row.level == "error")
                        or (
                            names == {"level", "cpu_pct", "memory_pct"}
                            and row.cpu_pct is not None
                            and row.memory_pct is not None
                        )
                    )
                )
            if not valid:
                raise ValueError("Invalid provider reading")
        if len({row.event_id for row in self.records}) != len(self.records):
            raise ValueError("Duplicate report event")
        return self


def bind(db, p, connector):
    kind = "delivery" if connector.provider == "github" else "server"
    if p.kind != kind:
        raise HTTPException(422, "This connector requires a matching project type.")
    source = connector.model_dump()
    if p.connector and p.connector != source:
        raise HTTPException(409, "Create a separate project for a different resource.")
    if not p.connector:
        p.connector = source
        if connector.provider == "github":
            if p.metric_name == "Value":
                p.metric_name = "Run duration (s)"
            if not p.alert_rules:
                p.alert_rules = {**alerts.rules(p), "consecutive": 1}
        record(db, p, "Configured " + connector.provider + " connector")


def report(db, p, data, live):
    if p.connector != {"provider": data.provider, "target": data.target}:
        raise HTTPException(
            409, "Report does not match the configured project resource."
        )
    origin = data.provider if live else data.provider + "-log"
    rows = sorted(data.records, key=lambda r: r.timestamp)
    return save_readings(db, p, rows, origin)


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


def readable(db, user, pid):
    require_member(user)
    p = db.scalar(select(Project).where(Project.id == pid, visible_to(user.id)))
    if not p:
        raise HTTPException(404, "Project not found.")
    return p


def describe(p, viewer=None):
    return {
        "id": p.id,
        "parent_id": p.parent_id,
        "interval": websites.period(p),
        "environment": (p.ops or {}).get("environment", "production"),
        **({"shared": True} if viewer is not None and viewer != p.owner_id else {}),
        "name": p.name,
        "kind": p.kind,
        "description": p.description,
        "metric_name": p.metric_name,
        "retention": p.retention,
        "retention_days": p.retention_days or 0,
        "key_active": p.key_digest is not None,
        "website": p.website,
        "connector": p.connector,
        "next_check": p.next_check,
        "created_at": p.created_at,
    }


def list_projects(db, user):
    require_member(user)
    return [
        describe(p, user.id)
        for p in db.scalars(
            select(Project).where(visible_to(user.id)).order_by(Project.id.desc())
        )
    ]


def history(db, user, pid, after=0):
    from .governance import permission

    project = readable(db, user, pid)
    entries = db.scalars(
        select(Observation)
        .where(Observation.project_id == pid, Observation.id > after)
        .order_by(Observation.id.desc())
        .limit(1000)
    )
    return {
        "project": {
            **describe(project, user.id),
            "permission": permission(db, user, project),
        },
        "oldest": db.scalar(select(func.min(Observation.id)).filter_by(project_id=pid))
        if after
        else None,
        "rules": alerts.rules(project),
        "incidents": alerts.feed(db, user, pid),
        "notifications": alerts.feed(db, user),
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


def fingerprint(data):
    return sha256(data.encode()).hexdigest()


def save_readings(db, p, rows, origin):
    # Import identity uses normalized content plus occurrence so repeated identical
    # lines in a file count, but re-importing the same batch is idempotent.
    at = int(time.time())
    pending = {}
    content = (
        fingerprint(
            json.dumps(
                [row.model_dump(exclude_none=True) for row in rows], sort_keys=True
            )
        )
        if origin == "file"
        else ""
    )
    for i, row in enumerate(rows):
        if origin != "file":
            key = fingerprint(origin.removesuffix("-log") + ":" + row.event_id)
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
            trace_id=getattr(row, "trace_id", None),
            metrics=row.model_dump(
                exclude_none=True, exclude={"timestamp", "event_id", "kind"}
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
        if origin == "file" or origin.endswith("-log"):
            record(db, p, f"Imported {len(pending)} readings")
        db.flush()
        from . import delivery, security_events

        for reading in pending.values():
            if origin in alerts.LIVE:
                alerts.evaluate(db, p, reading)
                delivery.received(db, p, reading)
            elif origin in {"security", "advisory"}:
                security_events.evaluate(db, p, reading)
        trim(db, p)
        if origin not in {"security", "advisory", "log", "business"}:
            p.queue_learning()
    return {"accepted": len(pending), "duplicates": len(rows) - len(pending)}


class Retention(Payload):
    days: int | None = Field(default=None, ge=0, le=3650)
    readings: Literal[1000, 5000, 10000]
    confirm: bool = False


def set_retention(db, p, body):
    from .maintenance import expire_readings

    days = (p.retention_days or 0) if body.days is None else body.days
    shorter = days and (not p.retention_days or days < p.retention_days)
    if (body.readings < p.retention or shorter) and not body.confirm:
        raise HTTPException(409, "Confirm the lower limit to remove older readings.")
    if body.readings != p.retention or days != (p.retention_days or 0):
        if body.readings < p.retention:
            db.execute(delete(ModelVersion).where(ModelVersion.project_id == p.id))
            p.queue_learning(invalidate=True)
        p.retention = body.readings
        p.retention_days = days or None
        expire_readings(db, p, int(time.time()))
        trim(db, p)
        record(
            db,
            p,
            f"Changed retention to {p.retention} readings · {days or 'unlimited'} days",
        )
        db.commit()
    return describe(p)


def trim(db, project):
    pid = project.id
    # Bound storage per project. The overview presents the last 1,000 arrivals.
    cutoff = db.scalar(
        select(Observation.id)
        .filter_by(project_id=pid)
        .order_by(Observation.id.desc())
        .offset(project.retention - 1)
        .limit(1)
    )
    if cutoff:
        db.execute(
            delete(Observation).where(
                Observation.project_id == pid, Observation.id < cutoff
            )
        )


def connect(db, p, verified):
    p.website, metrics = verified
    at = int(time.time())
    p.next_check = at + websites.period(p)
    websites.store_check(db, p, metrics, at)
    record(db, p, "Enabled website monitoring")


def monitor(db, user, pid, body):
    p = owned(db, user, pid, True)
    if p.kind != "api":
        raise HTTPException(422, "Choose a Website or API project.")
    if body.action == "connect":
        if not body.website or p.website:
            raise HTTPException(409, "Use an unconnected project and supply a website.")
        db.commit()  # Release the row lock while verifying the endpoint.
        verified = body.website.verify()
        db.expire_all()
        p = owned(db, user, pid, True)
        if p.website:
            raise HTTPException(409, "This project is already connected.")
        connect(db, p, verified)
    else:
        if not p.website or body.website:
            raise HTTPException(422, "Choose an existing website monitor.")
        if body.action == "pause":
            p.next_check = None
        elif body.action == "resume" and p.next_check is None:
            p.next_check = int(time.time()) + websites.period(p)
        elif body.action == "check" and p.next_check is not None:
            now = int(time.time())
            if p.next_check > now + websites.period(p) - 15:
                raise HTTPException(429, "Wait 15 seconds between checks.")
            p.next_check = now
        else:
            raise HTTPException(409, "Refresh the project and try again.")
        record(db, p, "Website monitoring · " + body.action)
    db.commit()
    return describe(p)


def create(db, user, body, *, parent_id=None, environment="production"):
    require_member(user, True)
    if body.website and (body.kind != "api" or body.records):
        raise HTTPException(422, "Use a Website or API project without a file.")
    if body.connector and (body.website or body.records):
        raise HTTPException(422, "Use one project source at setup.")
    if body.website:
        if parent_id is not None:
            owned(db, user, parent_id)
        db.commit()  # Release the connection before outbound HTTPS.
    verified = body.website.verify() if body.website else None
    # One quota for roots and children, serialized under the owner lock.
    db.refresh(user, with_for_update=True)
    if user.suspended:
        raise HTTPException(403, "This account is suspended.")
    require_member(user, True)
    if parent_id is not None:
        root = owned(db, user, parent_id, True)
        if root.parent_id:
            raise HTTPException(422, "Add services to the root project.")
    if db.scalar(
        select(func.count()).select_from(Project).filter_by(owner_id=user.id)
    ) >= (user.project_limit or 50):
        raise HTTPException(
            409, "This workspace has reached its project and service quota."
        )
    result = insert_project(db, user, body, parent_id, environment, verified)
    db.commit()
    return result


def insert_project(db, user, body, parent_id, environment, verified=None):
    """Caller holds the owner lock and has checked quota and ownership."""
    p = Project(
        owner_id=user.id,
        parent_id=parent_id,
        ops={"environment": environment},
        created_at=int(time.time()),
        **body.model_dump(exclude={"records", "website", "connector"}),
    )
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Choose a different project name.") from None
    record(
        db,
        p,
        "Created" if not parent_id else f"Created service in project #{parent_id}",
    )
    if body.connector:
        bind(db, p, body.connector)
    if verified:
        connect(db, p, verified)
    if body.records:
        save_readings(db, p, body.records, "file")
    return describe(p)


def remove(db, user, pid):
    current = owned(db, user, pid)
    if current.parent_id:
        owned(db, user, current.parent_id, True)
    p = owned(db, user, pid, True)
    if p.parent_id:
        # Remove incoming dependency edges before an ID can be reused.
        peers = db.scalars(
            select(Project)
            .where(
                Project.owner_id == user.id,
                (Project.id == p.parent_id) | (Project.parent_id == p.parent_id),
            )
            .order_by(Project.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        for peer in peers:
            deps = (peer.ops or {}).get("dependencies", [])
            if pid in deps:
                peer.ops = {**peer.ops, "dependencies": [v for v in deps if v != pid]}
    if db.scalar(select(Project.id).where(Project.parent_id == pid).limit(1)):
        raise HTTPException(
            409,
            "Remove the linked services first. Deleting the root would orphan their data.",
        )
    record(db, p, "Deleted")
    db.execute(delete(ReportSchedule).where(ReportSchedule.project_id == pid))
    db.execute(delete(Delivery).where(Delivery.project_id == pid))
    # Keep deletion atomic even on SQLite installations without FK enforcement.
    db.execute(delete(ModelVersion).where(ModelVersion.project_id == pid))
    db.execute(delete(Observation).where(Observation.project_id == pid))
    db.execute(delete(Incident).where(Incident.project_id == pid))
    db.execute(delete(ProjectAccess).where(ProjectAccess.project_id == pid))
    db.delete(p)
    db.commit()


def change_key(db, user, pid, enable):
    p = owned(db, user, pid, True)
    token = "sai_" + token_urlsafe(32) if enable else None
    p.key_digest = fingerprint(token) if token else None
    record(db, p, "Issued replacement ingest key" if token else "Revoked ingest key")
    db.commit()
    return {"key": token}


def authenticate_source(db, authorization):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.startswith("sai_"):
        raise HTTPException(401, "A project ingest key is required.")
    p = db.scalar(
        select(Project)
        .filter_by(key_digest=fingerprint(token))
        .where(Project.owner_id.in_(select(User.id).where(User.suspended.is_(False))))
        .with_for_update()
    )
    if not p:
        raise HTTPException(401, "Invalid project ingest key.")
    return p


def record_delivery(db, p, result, version, rejected=0):
    # Bound unique committed records, including OTLP. Roll back the whole packet on overflow.
    limit = db.scalar(select(User.ingest_limit).where(User.id == p.owner_id))
    if limit and result["accepted"]:
        now = int(time.time())
        minute = now // 60
        count = (
            case((Project.bucket == minute, func.coalesce(Project.used, 0)), else_=0)
            + result["accepted"]
        )
        changed = db.execute(
            update(Project)
            .where(Project.id == p.id, count <= limit)
            .ordered_values((Project.used, count), (Project.bucket, minute))
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            raise HTTPException(
                429,
                "Service ingestion quota exceeded. Retry in the next minute or split the batch.",
                headers={"Retry-After": str(60 - now % 60)},
            )
    stats = p.collector or {}
    p.collector = {
        "version": version
        if re.fullmatch(r"(?:agent|connector|otlp)/[0-9.]{1,15}", version)
        else "custom",
        "last": int(time.time()),
        "accepted": stats.get("accepted", 0) + result["accepted"],
        "duplicates": stats.get("duplicates", 0) + result["duplicates"],
        "rejected": stats.get("rejected", 0) + rejected,
    }


def ingest(db, authorization, event, version=""):
    from . import telemetry

    p = authenticate_source(db, authorization)
    if isinstance(event, telemetry.Packet):
        result = telemetry.store(db, p, event)
    elif isinstance(event, Report):
        result = report(db, p, event, True)
    else:
        result = save_readings(db, p, [event], "api")
    record_delivery(db, p, result, version)
    db.commit()
    return result
