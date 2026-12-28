"""Transactional incident notifications. Destinations are operator-provisioned per owner."""

import asyncio
import json
import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from http.client import HTTPSConnection
from urllib.parse import urlsplit

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .alerts import audit
from .database import Delivery, Incident, Project, User
from .private_settings import required, secret

log = logging.getLogger(__name__)


def destinations(uid):
    try:
        config = json.loads(secret("SENTINEL_DESTINATIONS", "{}")).get(str(uid), {})
        return {
            k: v
            for k, v in config.items()
            if k in {"slack", "teams", "webhook", "email"} and isinstance(v, str) and v
        }
    except (ValueError, AttributeError, RuntimeError):
        return {}


def available(uid):
    return sorted(destinations(uid))


def muted(cfg, now):
    return cfg.get("mute_from", 0) <= now < cfg.get("mute_until", 0)


def notify(db, p, i, event):
    cfg = p.ops or {}
    now = int(time.time())
    if event == "opened":
        from .response import opened

        delay = cfg.get("escalation", 0)
        i.escalate_at = now + delay * 60 if delay else None
        opened(db, p, i, now)
    elif i.ended:
        i.escalate_at = None
    if (
        (i.triage or {}).get("suppressed")
        and event not in {"escalated", "upgraded"}
        and i.severity == "Warning"
        and not (i.triage or {}).get("escalated")
    ):
        return
    if muted(cfg, now):
        return
    if cfg.get("critical_only") and i.severity != "Critical" and event != "escalated":
        return
    for name in cfg.get("channels", []):
        db.add(
            Delivery(
                project_id=p.id,
                incident_id=i.id,
                created=now,
                due=now,
                event=event,
                channel=name,
            )
        )


def send_mail(msg):
    with smtplib.SMTP_SSL(
        os.environ["SENTINEL_SMTP_HOST"],
        int(os.getenv("SENTINEL_SMTP_PORT", "465")),
        timeout=8,
        context=ssl.create_default_context(),
    ) as conn:
        if os.getenv("SENTINEL_SMTP_USER"):
            conn.login(
                os.environ["SENTINEL_SMTP_USER"],
                required("SENTINEL_SMTP_PASSWORD"),
            )
        conn.send_message(msg)


def transmit(channel, target, payload):
    # Text includes identifiers and enums only. No notes, URLs, identities or raw evidence.
    summary = "SentinelAI • service #{service} • incident #{incident} • {severity} • {signal} • {event}".format(
        **payload
    )
    if channel == "email":
        msg = EmailMessage()
        msg["Subject"] = summary
        msg["From"] = os.environ["SENTINEL_SMTP_FROM"]
        msg["To"] = target
        msg.set_content(summary)
        send_mail(msg)
        return
    url = urlsplit(target)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.fragment
        or url.port not in (443, None)
    ):
        raise ValueError("Invalid destination")
    body = {"text": summary}
    if channel == "webhook":
        body = payload
    if channel == "teams":
        body = {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "type": "AdaptiveCard",
                        "version": "1.2",
                        "body": [{"type": "TextBlock", "text": summary, "wrap": True}],
                    },
                }
            ],
        }
    conn = HTTPSConnection(url.hostname, timeout=8)
    try:
        conn.request(
            "POST",
            (url.path or "/") + ("?" + url.query if url.query else ""),
            json.dumps(body).encode(),
            {
                "Content-Type": "application/json",
                "Idempotency-Key": str(payload["delivery"]),
            },
        )
        if not 200 <= conn.getresponse().status < 300:
            raise OSError("Delivery rejected")
    finally:
        conn.close()


def send_one(engine):
    now = int(time.time())
    with Session(engine) as db:
        job = db.scalar(
            select(Delivery)
            .where(Delivery.due <= now)
            .order_by(Delivery.due, Delivery.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not job:
            return False
        p = db.get(Project, job.project_id)
        i = db.get(Incident, job.incident_id)
        cfg = p.ops or {} if p else {}
        if (
            not p
            or not i
            or i.project_id != job.project_id
            or job.channel not in cfg.get("channels", [])
            or db.get(User, p.owner_id).suspended
            or muted(cfg, now)
            or (job.event == "escalated" and (i.ended or i.acknowledged))
        ):
            job.status = "cancelled"
            job.due = None
            db.commit()
            return True
        if job.attempts >= 5:
            job.status = "failed"
            job.due = None
            db.commit()
            return True
        # SQLite ignores FOR UPDATE. Claim by version as well as by row lock.
        jid, attempt, channel = job.id, job.attempts + 1, job.channel
        claimed = db.execute(
            update(Delivery)
            .where(
                Delivery.id == jid,
                Delivery.due == job.due,
                Delivery.attempts == job.attempts,
                Delivery.status == job.status,
            )
            .values(attempts=attempt, status="sending", due=now + 90)
        )
        if claimed.rowcount != 1:
            return False
        target = destinations(p.owner_id).get(channel)
        payload = {
            "delivery": jid,
            "service": p.id,
            "incident": i.id,
            "severity": i.severity,
            "signal": i.signal,
            "event": job.event,
            "created": job.created,
        }
        db.commit()
    try:
        if not target:
            raise ValueError("Unavailable destination")
        transmit(channel, target, payload)
        status, due = "sent", None
    except Exception:  # noqa: BLE001 - external clients can include credentials in errors
        log.warning("Delivery %d via %s failed on attempt %d", jid, channel, attempt)
        # External errors may contain secret webhook paths. Persist only a safe outcome.
        status, due = (
            ("failed", None)
            if attempt >= 5
            else ("retry", int(time.time()) + 30 * 2 ** (attempt - 1))
        )
    with Session(engine) as db:
        job = db.scalar(
            select(Delivery).filter_by(id=jid, attempts=attempt).with_for_update()
        )
        if job:
            job.status = status
            job.due = due
            db.commit()
    return True


def close_gap(db, p, now, reason, reading):
    i = db.scalar(
        select(Incident).filter_by(project_id=p.id, origin="monitor", ended=None)
    )
    if not i:
        return
    i.ended = now
    i.outcome = "Recovered" if reading else "Dismissed"
    i.unread = True
    if reading:
        i.evidence = {
            **i.evidence,
            "recovery": {"at": now, "value": reason, "reading": reading},
        }
    else:
        i.notes = [*i.notes, {"at": now, "text": reason}]
    notify(db, p, i, i.outcome.lower())
    audit(db, p, f"{reason} · incident #{i.id}")


def received(db, p, row):
    cfg = p.ops or {}
    delay = cfg.get("heartbeat", 0)
    source = cfg.get("watch", "api")
    if source == "provider":
        source = (p.connector or {}).get("provider")
    if delay and row.origin == source and 0 <= row.received - row.observed <= delay:
        if not p.heartbeat_due:
            close_gap(db, p, row.received, "Reporting resumed", row.id)
        p.heartbeat_due = row.received + delay


def sweep(engine):
    now = int(time.time())
    with Session(engine) as db:
        projects = list(
            db.scalars(
                select(Project)
                .where(Project.heartbeat_due <= now)
                .order_by(Project.id)
                .limit(25)
                .with_for_update(skip_locked=True)
            )
        )
        for p in projects:
            cfg = p.ops or {}
            expected = p.heartbeat_due
            p.heartbeat_due = None
            if not cfg.get("heartbeat"):
                continue
            source = cfg.get("watch", "api")
            sample = {
                "reading": None,
                "at": expected,
                "value": f"No fresh {source} record within {cfg['heartbeat']}s",
            }
            i = Incident(
                project_id=p.id,
                origin="monitor",
                signal="silence",
                severity="Warning",
                opened=now,
                evidence={
                    "first": sample,
                    "latest": sample,
                    "trigger": 1,
                    "threshold": cfg["heartbeat"],
                },
            )
            db.add(i)
            db.flush()
            notify(db, p, i, "opened")
            audit(db, p, f"Missing reports · incident #{i.id}")
        db.commit()
        cases = list(
            db.scalars(
                select(Incident)
                .where(
                    Incident.escalate_at <= now,
                    Incident.ended.is_(None),
                    Incident.acknowledged.is_(None),
                )
                .limit(50)
                .with_for_update(skip_locked=True)
            )
        )
        for i in cases:
            p = db.get(Project, i.project_id)
            mute = (p.ops or {}).get("mute_until", 0)
            if muted(p.ops or {}, now):
                i.escalate_at = mute
                continue
            from .response import escalate

            if not escalate(db, p, i, now):
                continue
            i.unread = True
            notify(db, p, i, "escalated")

        db.commit()
        expired = list(
            db.scalars(
                select(Delivery.id)
                .where(Delivery.created < now - 30 * 86400, Delivery.due.is_(None))
                .limit(500)
            )
        )
        if expired:
            db.execute(delete(Delivery).where(Delivery.id.in_(expired)))
            db.commit()


async def run(engine):
    next_sweep = 0
    while True:
        try:
            if time.monotonic() >= next_sweep:
                await asyncio.to_thread(sweep, engine)
                next_sweep = time.monotonic() + 10
            worked = await asyncio.to_thread(send_one, engine)
        except Exception:  # noqa: BLE001 - isolate failures from worker lifespan
            log.error("Notification or reporting check failed. Retrying.")
            worked = False
        await asyncio.sleep(0.1 if worked else 3)
