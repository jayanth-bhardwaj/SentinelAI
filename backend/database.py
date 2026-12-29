import json
import os
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv
from sqlalchemy import (
    JSON,
    URL,
    BigInteger,
    ForeignKey,
    Index,
    String,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .private_settings import required, secret

ROOT = Path(__file__).resolve().parents[1]
if os.getenv("SENTINEL_ENV") != "production":
    load_dotenv(ROOT / ".env")


POOL_SIZE = 5
MAX_OVERFLOW = 10


def connect():
    url = secret("DATABASE_URL") or URL.create(
        "mysql+pymysql",
        username="sentinel",
        password=required("MYSQL_PASSWORD"),
        host="127.0.0.1",
        port=3307,
        database="sentinel",
        query={"charset": "utf8mb4"},
    )
    # The session lookup precedes the project lock. Once the lock is acquired,
    # imports and training must see commits made while waiting for that lock.
    options = {}
    if make_url(url).get_backend_name() in {"mysql", "mariadb"}:
        options.update(
            isolation_level="READ COMMITTED",
            pool_timeout=4,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
        )
        if make_url(url).drivername in {"mysql+pymysql", "mariadb+pymysql"}:
            options["connect_args"] = {"connect_timeout": 4}
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800, **options)


class Base(DeclarativeBase):
    pass


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeat"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    build: Mapped[str] = mapped_column(String(96))
    last_seen: Mapped[int] = mapped_column(BigInteger)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16))
    demo: Mapped[bool] = mapped_column(default=False)
    suspended: Mapped[bool] = mapped_column(default=False, server_default="0")

    organization: Mapped[dict | None] = mapped_column(JSON)
    project_limit: Mapped[int | None]
    ingest_limit: Mapped[int | None]


class Login(Base):
    __table_args__ = (Index("ix_session_user_expiry", "user_id", "expires"),)
    __tablename__ = "user_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires: Mapped[int] = mapped_column(BigInteger, index=True)

    device_id: Mapped[str | None] = mapped_column(String(32))
    device: Mapped[str | None] = mapped_column(String(64))
    started: Mapped[int | None] = mapped_column(BigInteger)


class Run(Base):
    __tablename__ = "simulation_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    service: Mapped[str] = mapped_column(String(40))
    scenario: Mapped[str] = mapped_column(String(40))
    started: Mapped[int] = mapped_column(BigInteger)
    stopped: Mapped[int | None] = mapped_column(BigInteger)
    evidence: Mapped[dict] = mapped_column(JSON)
    recovery: Mapped[dict | None] = mapped_column(JSON)


class Audit(Base):
    __table_args__ = (Index("ix_audit_account_time", "user_id", "at"),)
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    at: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(128))


def sessions():
    with Session(engine, expire_on_commit=False) as db:
        yield db


engine = connect()


class Project(Base):
    """A registered user's private workspace. Demo sessions cannot own projects."""

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_project_owner_name"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(20))
    metric_name: Mapped[str] = mapped_column(String(48))
    key_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    website: Mapped[str | None] = mapped_column(String(512))
    next_check: Mapped[int | None] = mapped_column(BigInteger, index=True)
    retention: Mapped[int] = mapped_column(default=10000, server_default="10000")
    retention_days: Mapped[int | None]
    purge_at: Mapped[int | None] = mapped_column(BigInteger, index=True)
    bucket: Mapped[int | None] = mapped_column(BigInteger)
    used: Mapped[int | None]
    alert_rules: Mapped[dict | None] = mapped_column(JSON)
    alert_state: Mapped[dict | None] = mapped_column(JSON)
    connector: Mapped[dict | None] = mapped_column(JSON)
    auto_train: Mapped[bool] = mapped_column(default=True, server_default="1")
    training_due: Mapped[int | None] = mapped_column(BigInteger, index=True)

    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", name="fk_service_root"), index=True
    )
    ops: Mapped[dict | None] = mapped_column(JSON)
    collector: Mapped[dict | None] = mapped_column(JSON)
    response_policy: Mapped[dict | None] = mapped_column(JSON)
    heartbeat_due: Mapped[int | None] = mapped_column(BigInteger, index=True)

    training_claim: Mapped[str | None] = mapped_column(String(32))

    def queue_learning(self, *, invalidate=False):
        import time

        if invalidate and self.training_claim:
            self.training_claim = None
            self.training_due = None
        if self.auto_train and self.training_due is None:
            self.training_due = int(time.time()) + 60


class ExactModel(TypeDecorator):
    """A JSON string preserves float round trips through MySQL's JSON encoder."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return json.dumps(value, allow_nan=False, separators=(",", ":"))

    def process_result_value(self, value, dialect):
        return json.loads(value)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    __table_args__ = (Index("ix_project_version", "project_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE")
    )
    origin: Mapped[str] = mapped_column(String(10))
    metric: Mapped[str] = mapped_column(String(24))
    trained: Mapped[int] = mapped_column(BigInteger)
    last_id: Mapped[int] = mapped_column()
    report: Mapped[dict] = mapped_column(JSON)
    artifact: Mapped[dict] = mapped_column(ExactModel)


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        Index("ix_project_received", "project_id", "received"),
        Index("ix_project_recent", "project_id", "id"),
        UniqueConstraint("project_id", "event_key", name="uq_observation_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE")
    )
    event_key: Mapped[str] = mapped_column(String(64))
    received: Mapped[int] = mapped_column(BigInteger)
    observed: Mapped[int | None] = mapped_column(BigInteger)
    origin: Mapped[str] = mapped_column(String(10))
    metrics: Mapped[dict] = mapped_column(JSON)
    trace_id: Mapped[str | None] = mapped_column(String(64), index=True)
    reviews: Mapped[dict | None] = mapped_column(JSON)


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        Index("ix_incident_project_active", "project_id", "ended"),
        Index("ix_incident_opened", "project_id", "opened"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE")
    )
    origin: Mapped[str] = mapped_column(String(10))
    signal: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(12))
    opened: Mapped[int] = mapped_column(BigInteger)
    acknowledged: Mapped[int | None] = mapped_column(BigInteger)
    ended: Mapped[int | None] = mapped_column(BigInteger)
    outcome: Mapped[str | None] = mapped_column(String(16))
    unread: Mapped[bool] = mapped_column(default=True)
    hits: Mapped[int] = mapped_column(default=1)
    evidence: Mapped[dict] = mapped_column(JSON)
    triage: Mapped[dict | None] = mapped_column(JSON)
    escalate_at: Mapped[int | None] = mapped_column(BigInteger, index=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)


class ProjectAccess(Base):
    """A pending invitation grants no project access."""

    __tablename__ = "project_access"
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), primary_key=True, index=True
    )
    invited: Mapped[int] = mapped_column(BigInteger)
    accepted: Mapped[int | None] = mapped_column(BigInteger)
    team: Mapped[str | None] = mapped_column(String(32))


class ReportSchedule(Base):
    __tablename__ = "report_schedules"
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    target_bp: Mapped[int | None]
    cadence: Mapped[str] = mapped_column(String(8))
    boundary: Mapped[int | None] = mapped_column(BigInteger)
    due: Mapped[int | None] = mapped_column(BigInteger, index=True)
    token: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(default=0)
    state: Mapped[str] = mapped_column(String(12))
    last_sent: Mapped[int | None] = mapped_column(BigInteger)


class Delivery(Base):
    __tablename__ = "notification_queue"
    # Receivers use this ID to suppress retries, even after queue cleanup.
    __table_args__: ClassVar[dict] = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    incident_id: Mapped[int]
    channel: Mapped[str] = mapped_column(String(12))
    event: Mapped[str] = mapped_column(String(16))
    created: Mapped[int] = mapped_column(BigInteger)
    due: Mapped[int | None] = mapped_column(BigInteger, index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(12), default="queued")


def visible_to(uid):
    shared = select(ProjectAccess.project_id).where(
        ProjectAccess.user_id == uid, ProjectAccess.accepted.is_not(None)
    )
    return (
        (Project.owner_id == uid)
        | Project.id.in_(shared)
        | Project.parent_id.in_(shared)
    )
