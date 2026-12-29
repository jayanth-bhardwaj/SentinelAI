import os
import re
import time
from collections import OrderedDict, deque
from hashlib import sha256
from secrets import token_urlsafe
from threading import Lock
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from . import (
    access,
    alerts,
    analytics,
    collectors,
    copilot,
    dashboard,
    discovery,
    github,
    governance,
    learning,
    maintenance,
    observability,
    operations,
    otlp_wire,
    projects,
    report_files,
    reports,
    response,
    runtime,
    telemetry,
    websites,
)
from .database import ROOT, Audit, Login, Run, User, sessions
from .simulator import Scenario, sample, snapshot

OTLP_PATHS = {"/v1/" + k for k in collectors.FORMATS}
app = FastAPI(
    title="SentinelAI",
    version=runtime.VERSION,
    lifespan=websites.lifespan,
    openapi_url=None if runtime.PRODUCTION else "/openapi.json",
)
DB = Annotated[Session, Depends(sessions)]
DEMO_ENABLED = os.getenv("SENTINEL_DEMO", "false").lower() == "true"
SECURE = os.getenv("COOKIE_SECURE", "true").lower() == "true"
COOKIE = "__Host-sentinel" if SECURE else "sentinel"
PROBE = COOKIE + "-probe"
FRAME_COOKIE = "__Host-sentinel-frame"
TTL = 8 * 3600
hasher = PasswordHasher()
dummy = hasher.hash(token_urlsafe(30))
attempts = OrderedDict()
lock = Lock()


def now():
    return int(time.time())


@app.middleware("http")
async def guards(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        # Non-simple header forces cross-origin callers through a denied preflight.
        if (
            request.headers.get("X-Sentinel") != "1"
            and request.url.path != "/api/ingest"
            and request.url.path not in OTLP_PATHS
        ) or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Request origin rejected"}, 403)
        path = request.url.path
        if request.method == "POST" and re.fullmatch(
            r"/api/projects(?:/[0-9]+/import)?", path
        ):
            # Both file import routes accept up to 1,000 normalized records.
            limit = 2 * 1024 * 1024
        elif path.startswith("/api/projects") or path in OTLP_PATHS:
            limit = 256 * 1024
        elif path == "/api/ingest":
            limit = 16 * 1024
        else:
            limit = 4096
        length = request.headers.get("content-length", "0")
        if not length.isascii() or not length.isdecimal() or len(length) > 12:
            return JSONResponse({"detail": "Invalid content length"}, 400)
        if int(length) > limit or "transfer-encoding" in request.headers:
            return JSONResponse({"detail": "Payload too large"}, 413)
    response = await call_next(request)
    if request.url.path.startswith("/api/") or request.url.path in {"/", "/index.html"}:
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,32}$")
    password: str = Field(min_length=12, max_length=128)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Check the supplied fields and try again."}, 422)


def digest(request: Request):
    # Do not fall through to a different account's cookie on an invalid tab token.
    if "X-Sentinel-Session" in request.headers:
        return sha256(
            b"tab:" + request.headers["X-Sentinel-Session"].encode()
        ).hexdigest()
    if request.headers.get("X-Sentinel-Mode") == "frame":
        return sha256(
            b"tab:" + request.cookies.get(FRAME_COOKIE, "").encode()
        ).hexdigest()
    return sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()


def current(request: Request, db: DB):
    user = db.scalar(
        select(User)
        .join(Login)
        .where(Login.digest == digest(request), Login.expires > now())
    )
    if not user or user.suspended or (user.demo and not DEMO_ENABLED):
        raise HTTPException(
            401, {"code": "session_required", "message": "Sign in to continue."}
        )
    return user


Actor = Annotated[User, Depends(current)]


def operator(user: Actor, db: DB):
    if not user.demo or user.role not in {"Analyst", "Administrator"}:
        raise HTTPException(
            403, "Simulations are only available in the demo workspace."
        )
    # Serialize scenario changes within each workspace.
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    return user


Operator = Annotated[User, Depends(operator)]


def audit(db, user, action):
    db.add(Audit(user_id=user.id, action=action, at=now()))


def profile(user):
    return {
        "username": "Demo analyst" if user.demo else user.username,
        "role": user.role,
        "demo": user.demo,
    }


@app.post("/api/session-probe")
def session_probe(response: Response):
    # Non-secret, short-lived test of the full browser / proxy cookie round trip.
    nonce = token_urlsafe(16)
    response.set_cookie(
        PROBE, nonce, max_age=60, httponly=True, secure=SECURE, samesite="lax"
    )
    return {"probe": nonce}


def frame_cookie(response: Response, token: str):
    # Python 3.12 does not yet expose the Partitioned cookie attribute.
    # Only server-generated URL-safe tokens (or the empty logout value) reach here.
    response.headers.append(
        "Set-Cookie",
        f"{FRAME_COOKIE}={token}; Path=/; Max-Age={TTL if token else 0}; Secure; HttpOnly; SameSite=None; Partitioned",
    )


def issue(request, response, db, user, action):
    probe = request.headers.get("X-Sentinel-Probe")
    mode = request.headers.get("X-Sentinel-Mode")
    use_tab = mode in {"tab", "frame"} or bool(
        probe and request.cookies.get(PROBE) != probe
    )
    token = token_urlsafe(32)
    db.execute(delete(Login).where(Login.digest == digest(request)))
    db.add(
        Login(
            digest=sha256((("tab:" if use_tab else "") + token).encode()).hexdigest(),
            user_id=user.id,
            expires=now() + TTL,
            started=now(),
            device_id=token_urlsafe(18),
            device=governance.device_name(request.headers.get("user-agent", "")),
        )
    )
    audit(db, user, action)
    db.commit()
    if mode == "frame":
        frame_cookie(response, token)
    if use_tab:
        # Only fresh, authenticated sessions can return a tab token. Never export cookies.
        return {**profile(user), "tabToken": token}
    response.set_cookie(
        COOKIE, token, max_age=TTL, httponly=True, secure=SECURE, samesite="lax"
    )
    return profile(user)


def throttle(request: Request):
    key = (request.client.host if request.client else "local", request.url.path)
    limit_attempts(key)


def limit_attempts(key):
    with lock:
        at = time.monotonic()
        cutoff = at - 60
        # Keep keys in last-accepted order. Inactive clients leave no permanent entry.
        while attempts and next(iter(attempts.values()))[-1] <= cutoff:
            attempts.popitem(last=False)
        queue = attempts.setdefault(key, deque())
        while queue and queue[0] <= cutoff:
            queue.popleft()
        if len(queue) >= 12:
            raise HTTPException(429, "Too many attempts. Wait one minute.")
        queue.append(at)
        attempts.move_to_end(key)


@app.exception_handler(PoolTimeout)
@app.exception_handler(OperationalError)
async def database_unavailable(request, exc):
    return JSONResponse(
        {"detail": "Database unavailable. Try again shortly."},
        status_code=503,
        headers={"Retry-After": "5"},
    )


@app.get("/api/version")
def version():
    return {"version": runtime.VERSION}


@app.get("/api/ready")
def ready(db: DB):
    if (
        not runtime.PRODUCTION
        and db.get_bind().dialect.name in {"mysql", "mariadb"}
        and not runtime.current(db)
    ):
        raise HTTPException(
            503, "Database schema needs attention.", headers={"Retry-After": "15"}
        )
    if runtime.PRODUCTION and not runtime.worker_ready(db, now()):
        raise HTTPException(
            503, "Worker or schema unavailable.", headers={"Retry-After": "15"}
        )
    if maintenance.overdue(db, now()):
        raise HTTPException(
            503, "Scheduled work is overdue.", headers={"Retry-After": "15"}
        )
    return {"status": "ready"}


@app.get("/api/health")
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/me")
def me(user: Actor):
    return profile(user)


@app.get("/api/demo")
def demo_status():
    return {"enabled": DEMO_ENABLED}


@app.post("/api/demo", dependencies=[Depends(throttle)])
def demo(request: Request, response: Response, db: DB):
    if not DEMO_ENABLED:
        raise HTTPException(404, "Demo unavailable.")
    user = User(username="demo:" + token_urlsafe(16), role="Analyst", demo=True)
    db.add(user)
    db.flush()
    return issue(request, response, db, user, "Demo workspace created")


@app.post("/api/register", dependencies=[Depends(throttle)])
def register(body: Credentials, request: Request, response: Response, db: DB):
    if os.getenv("SENTINEL_REGISTRATION", "open") != "open":
        raise HTTPException(403, "Registration is closed. Contact your administrator.")
    user = User(
        username=body.username.lower(),
        password_hash=hasher.hash(body.password),
        role="Member",
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Username unavailable.")
    return issue(request, response, db, user, "Account created")


@app.post("/api/login", dependencies=[Depends(throttle)])
def login(body: Credentials, request: Request, response: Response, db: DB):
    user = db.scalar(
        select(User).where(User.username == body.username.lower(), User.demo.is_(False))
    )
    try:
        hasher.verify(user.password_hash if user else dummy, body.password)
    except VerifyMismatchError:
        if user:
            audit(db, user, "Failed sign-in")
            db.commit()
        raise HTTPException(401, "Invalid username or password.")
    if not user or user.suspended:
        raise HTTPException(401, "Invalid username or password.")
    # A password change or suspension may have completed during verification.
    verified = user.password_hash
    db.refresh(user, with_for_update=True)
    if user.suspended or verified != user.password_hash:
        raise HTTPException(401, "Invalid username or password.")
    return issue(request, response, db, user, "Signed in")


def verify_password(user, password):
    limit_attempts(("verify", user.id))
    try:
        hasher.verify(user.password_hash, password)
    except VerifyMismatchError:
        raise HTTPException(403, "Check your current password.")


@app.post("/api/security/password")
def change_password(body: access.PasswordChange, user: Actor, db: DB):
    projects.require_member(user)
    db.refresh(user, with_for_update=True)
    verify_password(user, body.password)
    if body.password == body.new_password:
        raise HTTPException(422, "Choose a different password.")
    user.password_hash = hasher.hash(body.new_password)
    db.execute(delete(Login).where(Login.user_id == user.id))
    audit(db, user, "Changed password and revoked all sessions")
    db.commit()
    return {"ok": True}


@app.get("/api/admin/accounts")
def accounts(
    user: Actor, db: DB, after: Annotated[int, Query(ge=0, le=2147483647)] = 0
):
    return access.accounts(db, user, after)


@app.post("/api/admin/accounts/{uid}")
def change_account(uid: int, body: access.AccountChange, user: Actor, db: DB):
    return access.change(db, user, uid, body, verify_password)


@app.get("/api/projects/{pid}/access")
def project_access(pid: int, user: Actor, db: DB):
    return access.members(db, user, pid)


@app.post("/api/projects/{pid}/access")
def share_project(pid: int, body: access.Share, user: Actor, db: DB):
    limit_attempts(("share", user.id))
    return access.share(db, user, pid, body)


@app.post("/api/invitations/{pid}")
def invitation(pid: int, body: access.Reply, user: Actor, db: DB):
    return access.reply(db, user, pid, body)


@app.get("/api/security")
def security(request: Request, user: Actor, db: DB):
    projects.require_member(user)
    at = now()
    failures = list(
        db.scalars(
            select(Audit.at)
            .where(
                Audit.user_id == user.id,
                Audit.action == "Failed sign-in",
                Audit.at >= at - 86400,
            )
            .order_by(Audit.at.desc())
        )
    )
    others = list(
        db.scalars(
            select(Login)
            .where(
                Login.user_id == user.id,
                Login.expires > at,
                Login.digest != digest(request),
            )
            .order_by(Login.expires.desc())
        )
    )
    return {
        "other_sessions": [session.expires for session in others],
        "devices": [
            {
                "id": session.device_id,
                "label": session.device or "Older session",
                "started": session.started,
                "expires": session.expires,
            }
            for session in others
        ],
        "failures_day": len(failures),
        "failures_10m": sum(t >= at - 600 for t in failures),
        "latest_failure": failures[0] if failures else None,
        "activity": db.scalars(
            select(Audit)
            .where(
                Audit.user_id == user.id,
                Audit.action.in_(
                    [
                        "Account created",
                        "Failed sign-in",
                        "Signed in",
                        "Signed out",
                        "Revoked other sessions",
                        "Revoked device session",
                    ]
                ),
            )
            .order_by(Audit.id.desc())
            .limit(30)
        ).all(),
    }


@app.post("/api/security/devices/{device_id}/revoke")
def revoke_device(device_id: str, request: Request, user: Actor, db: DB):
    return governance.revoke(db, user, digest(request), device_id)


@app.get("/api/organization")
def organization(user: Actor, db: DB):
    return governance.directory(db, user)


@app.post("/api/organization")
def edit_organization(body: governance.TeamChange, user: Actor, db: DB):
    return governance.change(db, user, body)


app.middleware("http")(observability.observe)


@app.get("/internal/metrics", include_in_schema=False)
def metrics(request: Request, db: DB):
    observability.authorize(request.headers.get("authorization"))
    return Response(
        observability.exposition(governance.platform_snapshot(db)),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/admin/health")
def platform_health(user: Actor, db: DB):
    return governance.health(db, user)


@app.get("/api/jobs")
def job_summary(user: Actor, db: DB):
    return governance.jobs(db, user)


@app.post("/api/projects/{pid}/retry")
def retry_failed(pid: int, body: governance.Retry, user: Actor, db: DB):
    limit_attempts(("retry", user.id))
    return governance.retry(db, user, pid, body)


@app.post("/api/security/revoke")
def revoke_sessions(request: Request, user: Actor, db: DB):
    projects.require_member(user)
    result = db.execute(
        delete(Login).where(
            Login.user_id == user.id,
            Login.digest != digest(request),
            Login.expires > now(),
        )
    )
    audit(db, user, "Revoked other sessions")
    db.commit()
    return {"revoked": result.rowcount}


@app.post("/api/logout")
def logout(request: Request, response: Response, user: Actor, db: DB):
    db.execute(delete(Login).where(Login.digest == digest(request)))
    audit(db, user, "Signed out")
    db.commit()
    if request.headers.get("X-Sentinel-Mode") == "frame":
        frame_cookie(response, "")
    elif "X-Sentinel-Session" not in request.headers:
        response.delete_cookie(COOKIE, secure=SECURE, httponly=True, samesite="lax")
    return {"ok": True}


def read_snapshot(user: User, db: Session, minutes: int):
    at = now()
    events = db.scalars(
        select(Audit)
        .where(Audit.user_id == user.id)
        .order_by(Audit.id.desc())
        .limit(100)
    ).all()
    if not user.demo:
        return {
            "at": at,
            "projects": projects.list_projects(db, user),
            "invitations": access.invitations(db, user),
            "notifications": alerts.feed(db, user),
            "events": events,
            "series": [],
            "services": [],
            "runs": [],
        }
    runs = db.scalars(
        select(Run).where(Run.user_id == user.id).order_by(Run.id.desc()).limit(100)
    ).all()
    return dict(**snapshot(at, runs, minutes), runs=runs, events=events, projects=[])


@app.get("/api/overview")
def overview(user: Actor, db: DB, minutes: Annotated[int, Query(ge=1, le=60)] = 15):
    return read_snapshot(user, db, minutes)


class WorkspaceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: int = Field(default=15, ge=1, le=60)


@app.post("/api/workspace")
def workspace(query: WorkspaceQuery, user: Actor, db: DB):
    # Verify identity and load readings in one request under the same session.
    return {"profile": profile(user), **read_snapshot(user, db, query.minutes)}


@app.post("/api/runs", status_code=201)
def start(body: Scenario, user: Operator, db: DB):
    if db.scalar(
        select(Run)
        .where(Run.user_id == user.id, Run.stopped.is_(None))
        .with_for_update()
    ):
        raise HTTPException(409, "Stop the active simulation first.")
    at = now()
    run = Run(
        user_id=user.id,
        **body.model_dump(),
        started=at,
        evidence=sample(body.service, at, body.scenario),
    )
    db.add(run)
    db.flush()
    audit(db, user, f"Started #{run.id} · {body.scenario} · {body.service}")
    db.commit()
    return run


@app.post("/api/runs/{run_id}/stop")
def stop(run_id: int, user: Operator, db: DB):
    run = db.scalar(
        select(Run).where(Run.id == run_id, Run.user_id == user.id).with_for_update()
    )
    if not run:
        raise HTTPException(404, "Simulation not found.")
    if run.stopped is None:
        run.stopped = now()
        run.recovery = sample(run.service, run.stopped)
        audit(db, user, f"Stopped #{run.id} · {run.service} · {run.recovery['status']}")
        db.commit()
    return run


@app.post("/api/discovery/github")
def inspect_repo(source: projects.Connector, user: Actor, db: DB):
    projects.require_member(user, True)
    limit_attempts(("github", user.id))
    db.rollback()
    return discovery.discover(source)


@app.post("/api/discovery/setup", status_code=201)
def create_plan(body: discovery.Plan, user: Actor, db: DB):
    return discovery.setup(db, user, body)


@app.post("/api/projects", status_code=201)
def create_project(body: projects.NewProject, user: Actor, db: DB):
    if body.website:
        limit_attempts(("website", user.id))
    return projects.create(db, user, body)


@app.post("/api/projects/{pid}/connector")
def configure_connector(pid: int, body: projects.Connector, user: Actor, db: DB):
    p = projects.owned(db, user, pid, True)
    projects.bind(db, p, body)
    db.commit()
    return projects.describe(p)


@app.post("/api/projects/{pid}/public-runs")
def fetch_github(pid: int, user: Actor, db: DB):
    project = projects.owned(db, user, pid)
    projects.require_member(user, True)
    limit_attempts(("github", user.id))
    connector = project.connector
    db.rollback()
    return github.public_runs(connector).model_dump(exclude_none=True)


@app.post("/api/projects/{pid}/report")
def import_report(pid: int, body: projects.Report, user: Actor, db: DB):
    p = projects.owned(db, user, pid, True)
    result = projects.report(db, p, body, False)
    db.commit()
    return result


@app.get("/api/projects/{pid}/analytics")
def analytics_report(pid: int, user: Actor, db: DB):
    project = projects.readable(db, user, pid)
    rows = analytics.recent(db, pid)
    saved = learning.versions(db, pid)
    db.expunge_all()
    db.rollback()
    return {
        **analytics.analyze(pid, rows, saved),
        "learning": learning.describe(project, rows, saved),
    }


@app.post("/api/projects/{pid}/models")
def model_command(pid: int, body: learning.Command, user: Actor, db: DB):
    limit_attempts(("training", user.id))
    return learning.run_command(db, projects.owned(db, user, pid, True), body)


@app.post("/api/projects/{pid}/analytics/{rid}")
def review_finding(pid: int, rid: int, body: analytics.Review, user: Actor, db: DB):
    return analytics.review(db, projects.owned(db, user, pid, True), rid, body)


@app.post("/api/projects/{pid}/copilot")
def ask_copilot(pid: int, body: copilot.Question, user: Actor, db: DB):
    project = projects.readable(db, user, pid)
    limit_attempts(("copilot", user.id))
    incidents = [
        i
        for i in alerts.feed(db, user, pid)
        if i["origin"] not in {"security", "advisory", "monitor"}
    ]
    rows = analytics.recent(db, pid)
    saved = learning.versions(db, pid)
    db.expunge_all()
    db.rollback()
    return copilot.investigate(
        body, rows, incidents, analytics.analyze(pid, rows, saved), project.metric_name
    )


@app.post("/api/projects/{pid}/rules")
def configure_rules(pid: int, body: alerts.Rules, user: Actor, db: DB):
    return alerts.configure(db, projects.owned(db, user, pid, True), body)


@app.post("/api/projects/{pid}/incidents/{iid}")
def update_incident(pid: int, iid: int, body: alerts.Action, user: Actor, db: DB):
    return governance.incident_action(db, user, pid, iid, body)


@app.post("/api/projects/{pid}/monitor")
def monitor_project(pid: int, body: projects.Monitor, user: Actor, db: DB):
    limit_attempts(("website", user.id))
    return projects.monitor(db, user, pid, body)


@app.get("/api/projects/{pid}")
def project_readings(
    pid: int,
    user: Actor,
    db: DB,
    after: Annotated[int, Query(ge=0, le=9007199254740991)] = 0,
):
    return projects.history(db, user, pid, after)


@app.post("/api/projects/{pid}/retention")
def change_retention(pid: int, body: projects.Retention, user: Actor, db: DB):
    return projects.set_retention(db, projects.owned(db, user, pid, True), body)


@app.post("/api/projects/{pid}/import")
def import_readings(pid: int, body: projects.Batch, user: Actor, db: DB):
    p = projects.owned(db, user, pid, True)
    result = projects.save_readings(db, p, body.records, "file")
    db.commit()
    return result


@app.post("/api/projects/{pid}/key")
def issue_key(pid: int, user: Actor, db: DB):
    return projects.change_key(db, user, pid, True)


@app.delete("/api/projects/{pid}/key")
def revoke_key(pid: int, user: Actor, db: DB):
    return projects.change_key(db, user, pid, False)


@app.delete("/api/projects/{pid}")
def remove_project(pid: int, user: Actor, db: DB):
    projects.remove(db, user, pid)
    return {"ok": True}


@app.post("/api/ingest")
def ingest_event(
    body: projects.Event | projects.Report | telemetry.Packet, request: Request, db: DB
):
    return projects.ingest(
        db,
        request.headers.get("authorization", ""),
        body,
        request.headers.get("x-sentinel-collector", ""),
    )


@app.post("/v1/{signal}")
def otlp(
    signal: collectors.Signal,
    request: Request,
    db: DB,
    payload: Annotated[tuple, Depends(otlp_wire.payload)],
):
    body, binary = payload
    result = collectors.receive(
        db, request.headers.get("authorization", ""), signal, body
    )
    return otlp_wire.reply(signal, result) if binary else result


@app.post("/api/projects/{pid}/bulk-services")
def bulk_services(pid: int, body: collectors.Bulk, user: Actor, db: DB):
    return collectors.onboard(db, user, pid, body)


@app.post("/api/projects/{pid}/metric")
def metric_definition(pid: int, body: collectors.Measure, user: Actor, db: DB):
    return collectors.define(db, user, pid, body)


@app.post("/api/projects/{pid}/validate-connector")
def validate_connector(pid: int, body: projects.Report, user: Actor, db: DB):
    return collectors.validate(db, user, pid, body)


@app.post("/api/projects/{pid}/services", status_code=201)
def add_service(pid: int, body: operations.Service, user: Actor, db: DB):
    if body.project.website:
        limit_attempts(("website", user.id))
    return projects.create(
        db, user, body.project, parent_id=pid, environment=body.environment
    )


@app.get("/api/projects/{pid}/response-policy")
def read_policy(pid: int, user: Actor, db: DB):
    return response.describe(db, user, pid)


@app.post("/api/projects/{pid}/response-policy")
def configure_policy(pid: int, body: response.Policy, user: Actor, db: DB):
    return response.configure(db, user, pid, body)


@app.get("/api/projects/{pid}/incidents/{iid}/report")
def incident_report(pid: int, iid: int, user: Actor, db: DB):
    return response.report(db, user, pid, iid)


@app.get("/api/dashboard/security")
def security_queue(user: Actor, db: DB):
    return response.security_queue(db, user)


@app.get("/api/projects/{pid}/reports")
def service_report(
    pid: int,
    user: Actor,
    db: DB,
    period: reports.Period = "daily",
    anchor: int | None = Query(None, ge=0, le=253402300799),
    output: Literal["json", "pdf", "csv"] = "json",
):
    if output != "json":
        limit_attempts(("export", user.id))
    report = reports.read(db, user, pid, period, anchor)
    if output == "json":
        return report
    db.rollback()
    data = report["report"]
    pdf = output == "pdf"
    return Response(
        report_files.pdf_bytes(data) if pdf else report_files.csv_bytes(data),
        media_type="application/pdf" if pdf else "text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="sentinel-{pid}-{data["start"]}.{output}"'
        },
    )


@app.post("/api/projects/{pid}/report-settings")
def report_settings(pid: int, body: reports.Settings, user: Actor, db: DB):
    return reports.configure(db, user, pid, body)


@app.get("/api/dashboard")
def overview_dashboard(user: Actor, db: DB, minutes: int = Query(60, ge=5, le=10080)):
    return dashboard.read(db, user, minutes)


@app.get("/api/projects/{pid}/operations")
def operations_view(pid: int, user: Actor, db: DB):
    return operations.summary(db, user, pid)


@app.post("/api/projects/{pid}/operations")
def operations_settings(pid: int, body: operations.Options, user: Actor, db: DB):
    return operations.configure(db, user, pid, body)


@app.get("/api/projects/{pid}/explore")
def explore(
    pid: int,
    user: Actor,
    db: DB,
    start: int = Query(0, ge=0, le=253402300799),
    end: int = Query(253402300799, ge=0, le=253402300799),
    before: int = Query(0, ge=0, le=9007199254740991),
    origin: str = Query("", max_length=10),
    trace: str = Query("", max_length=64),
    route: str = Query("", max_length=96),
    all_services: bool = False,
    transaction: str = Query("", pattern=r"^([0-9a-f]{32})?$"),
):
    return operations.explore(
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
        transaction,
    )


@app.get("/api/projects/{pid}/posture")
def posture(pid: int, user: Actor, db: DB):
    return operations.posture(db, user, pid)


@app.get("/api/projects/{pid}/window")
def window(pid: int, user: Actor, db: DB, minutes: int = Query(60, ge=1, le=10080)):
    return operations.window(db, user, pid, minutes)


@app.post("/api/projects/{pid}/incidents/{iid}/triage")
def case_review(pid: int, iid: int, body: operations.Triage, user: Actor, db: DB):
    return operations.triage(db, user, pid, iid, body)


if (ROOT / "frontend/dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist", html=True))
