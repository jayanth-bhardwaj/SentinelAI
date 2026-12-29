"""UTC calendar windows, availability evidence and opt-in report delivery."""

import asyncio
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from secrets import token_hex
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from . import alerts, business, delivery, projects
from .database import Incident, Observation, Project, ReportSchedule, User

Period = Literal["daily", "weekly", "monthly"]
METRICS = ("cpu_pct", "memory_pct", "disk_pct", "db_pct", "latency_ms", "value")
log = logging.getLogger(__name__)


class Settings(projects.Payload):
    cadence: Literal["off", "daily", "weekly", "monthly"]
    target_bp: int | None = Field(default=None, ge=1, le=10000)


def bounds(period, anchor):
    start = datetime.fromtimestamp(anchor, UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    if period == "monthly":
        start = start.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    elif period == "weekly":
        start -= timedelta(days=start.weekday())
        end = start + timedelta(days=7)
    else:
        end = start + timedelta(days=1)
    return int(start.timestamp()), int(end.timestamp())


def ready(uid):
    return bool(
        delivery.destinations(uid).get("email")
        and os.getenv("SENTINEL_SMTP_HOST")
        and os.getenv("SENTINEL_SMTP_FROM")
    )


def options(schedule, user, p):
    owner = user.id == p.owner_id and user.role != "Viewer"
    info = {"target_bp": schedule.target_bp if schedule else None, "owner": owner}
    if owner:
        info.update(
            {
                "available": ready(p.owner_id),
                "cadence": schedule.cadence if schedule else "off",
                "state": schedule.state if schedule else "off",
                "due": schedule.due if schedule else None,
                "last_sent": schedule.last_sent if schedule else None,
            }
        )
    return info


def configure(db, user, pid, body):
    p = projects.owned(db, user, pid, True)
    if body.cadence != "off" and not ready(p.owner_id):
        raise HTTPException(
            409, "Configure an approved email destination and SMTP first."
        )
    cfg = db.get(ReportSchedule, pid, with_for_update=True)
    if cfg is None:
        cfg = ReportSchedule(project_id=pid)
        db.add(cfg)
    if cfg.cadence != body.cadence or cfg.state == "failed":
        cfg.cadence = body.cadence
        cfg.state = "off" if body.cadence == "off" else "scheduled"
        cfg.boundary = cfg.due = (
            None if body.cadence == "off" else bounds(body.cadence, time.time())[1]
        )
        cfg.attempts = 0
        cfg.token = None
    cfg.target_bp = body.target_bp
    alerts.audit(db, p, "Updated SLA target and report schedule · " + body.cadence)
    db.commit()
    return options(cfg, user, p)


def mean(values):
    return round(sum(values) / len(values), 2) if values else None


def summarize(db, p, period, anchor, now, target):
    start, boundary = bounds(period, anchor)
    end = min(boundary, now + 1)
    step = 3600 if period == "daily" else 86400
    bins = [
        {
            "at": at,
            "samples": 0,
            "checks": 0,
            "passed": 0,
            "incidents": 0,
            **{k: [] for k in METRICS},
        }
        for at in range(start, end, step)
    ]
    if not bins:
        raise HTTPException(422, "Select a period that has begun.")
    rows = db.execute(
        select(Observation.received, Observation.origin, Observation.metrics).where(
            Observation.project_id == p.id,
            Observation.received >= start,
            Observation.received < end,
        )
    )
    requests = errors = expected = 0
    stages = {}
    for at, origin, m in rows:
        b = bins[(at - start) // step]
        b["samples"] += 1
        if origin == "website":
            b["checks"] += 1
            b["passed"] += int(100 <= m.get("status", 600) < 400)
        if origin == "request":
            requests += 1
            errors += int(business.failed(m))
            expected += int(bool(m.get("expected")))
        if origin == "business":
            stages[m["stage"]] = stages.get(m["stage"], 0) + 1
        for k in METRICS:
            if isinstance(m.get(k), (int, float)):
                b[k].append(m[k])
    averages = {k: mean([v for b in bins for v in b[k]]) for k in METRICS}
    total = {k: sum(b[k] for b in bins) for k in ("checks", "passed", "samples")}
    for b in bins:
        for k in METRICS:
            b[k] = mean(b[k])
    # Evaluate the incident lifecycle as of the exclusive window end.
    incidents = db.execute(
        select(
            Incident.id,
            Incident.signal,
            Incident.opened,
            Incident.ended,
            Incident.outcome,
            Incident.severity,
            Incident.evidence["samples"][0]["at"].as_integer(),
            Incident.evidence["first"]["at"].as_integer(),
        )
        .where(
            Incident.project_id == p.id,
            Incident.opened < end,
            or_(Incident.ended.is_(None), Incident.ended >= start),
        )
        .order_by(Incident.opened.desc(), Incident.id.desc())
        .execution_options(yield_per=250)
    )
    detected = []
    resolved = []
    cases = []
    active = opened = closed = critical = 0
    for iid, signal, at, ended, outcome, severity, earliest, first in incidents:
        finished = ended is not None and ended < end
        if at >= start:
            opened += 1
            critical += int(severity == "Critical")
            bins[(at - start) // step]["incidents"] += 1
            evidence = earliest if earliest is not None else first
            if isinstance(evidence, int) and 0 < evidence <= at:
                detected.append(at - evidence)
        if finished:
            closed += 1
            if outcome in {"Recovered", "Resolved"} and ended >= at:
                resolved.append(ended - at)
        else:
            active += 1
        if len(cases) < 100:
            cases.append(
                {
                    "id": iid,
                    "signal": signal,
                    "severity": severity,
                    "opened": at,
                    "ended": ended if finished else None,
                    "status": outcome if finished else "Open",
                }
            )
    checks = total["checks"]
    passed = total["passed"]
    return {
        "service": p.name,
        "id": p.id,
        "metric_name": p.metric_name,
        "period": period,
        "start": start,
        "end": end,
        "complete": end == boundary,
        "target_bp": target,
        **total,
        "availability": round(100 * passed / checks, 4) if checks else None,
        "sla": (
            "No checks"
            if not checks
            else "No target"
            if target is None
            else "Met"
            if 10000 * passed >= target * checks
            else "Below target"
        ),
        "requests": requests,
        "errors": errors,
        "expected": expected,
        "business": stages,
        "averages": averages,
        "trend": bins,
        "opened": opened,
        "closed": closed,
        "active": active,
        "critical": critical,
        "mttd": mean(detected),
        "mttr": mean(resolved),
        "detected": len(detected),
        "resolved": len(resolved),
        "cases": cases,
        "case_count": active + closed,
    }


def read(db, user, pid, period, anchor):
    p = projects.readable(db, user, pid)
    cfg = db.get(ReportSchedule, pid)
    now = int(time.time())
    if anchor is not None and anchor > now:
        raise HTTPException(422, "Select today or a date in the past.")
    settings = options(cfg, user, p)
    return {
        "settings": settings,
        "report": summarize(
            db,
            p,
            period,
            anchor if anchor is not None else now,
            now,
            settings["target_bp"],
        ),
    }


def mail(recipient, report):
    from .report_files import csv_bytes, pdf_bytes

    msg = EmailMessage()
    msg["From"] = os.environ["SENTINEL_SMTP_FROM"]
    msg["To"] = recipient
    msg["Subject"] = f"SentinelAI {report['period']} report · service #{report['id']}"
    msg.set_content(
        "Attached are the service summary and supporting data for the completed UTC period."
    )
    for ext, mime, render in (
        ("pdf", "application/pdf", pdf_bytes),
        ("csv", "text/csv", csv_bytes),
    ):
        main, sub = mime.split("/")
        msg.add_attachment(
            render(report), maintype=main, subtype=sub, filename="sentinel." + ext
        )
    delivery.send_mail(msg)


def send_due(engine):
    now = int(time.time())
    token = token_hex(16)
    with Session(engine) as db:
        cfg = db.scalar(
            select(ReportSchedule)
            .where(ReportSchedule.due <= now)
            .order_by(ReportSchedule.due)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if cfg is None:
            return False
        pid = cfg.project_id
        claimed = db.execute(
            update(ReportSchedule)
            .where(
                ReportSchedule.project_id == pid,
                ReportSchedule.due == cfg.due,
                ReportSchedule.token == cfg.token,
            )
            .values(
                token=token, state="sending", due=now + 300, attempts=cfg.attempts + 1
            )
        )
        if claimed.rowcount != 1:
            return False
        db.commit()
    success = False
    try:
        with Session(engine) as db:
            cfg = db.get(ReportSchedule, pid)
            if not cfg or cfg.token != token:
                return True
            p = db.get(Project, pid)
            user = db.get(User, p.owner_id)
            if (
                user.suspended
                or user.role == "Viewer"
                or not ready(user.id)
                or cfg.attempts > 5
            ):
                raise ValueError("Unavailable schedule")
            target = delivery.destinations(user.id)["email"]
            result = summarize(db, p, cfg.cadence, cfg.boundary - 1, now, cfg.target_bp)
        mail(target, result)
        success = True
    except Exception:  # noqa: BLE001 - never expose SMTP details or addresses
        log.warning("Report delivery failed for service %d", pid)
    with Session(engine) as db:
        cfg = db.get(ReportSchedule, pid, with_for_update=True)
        if not cfg or cfg.token != token:
            return True
        cfg.token = None
        if success:
            cfg.last_sent = now
            cfg.attempts = 0
            cfg.boundary = cfg.due = bounds(cfg.cadence, now)[1]
            cfg.state = "scheduled"
        elif cfg.attempts >= 5:
            cfg.state = "failed"
            cfg.due = None
        else:
            cfg.state = "retry"
            cfg.due = now + 60 * 2 ** (cfg.attempts - 1)
        db.commit()
    return True


async def worker(engine):
    while True:
        worked = await asyncio.to_thread(send_due, engine)
        await asyncio.sleep(0.5 if worked else 15)
