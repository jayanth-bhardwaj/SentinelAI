import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import JSON, URL, BigInteger, ForeignKey, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def connect():
    url = os.getenv("DATABASE_URL") or URL.create(
        "mysql+pymysql",
        username="sentinel",
        password=os.environ["MYSQL_PASSWORD"],
        host="127.0.0.1",
        port=3307,
        database="sentinel",
        query={"charset": "utf8mb4"},
    )
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16))
    demo: Mapped[bool] = mapped_column(default=False)


class Login(Base):
    __tablename__ = "user_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires: Mapped[int] = mapped_column(BigInteger)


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
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    at: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(128))


def sessions():
    with Session(engine, expire_on_commit=False) as db:
        yield db


engine = connect()
