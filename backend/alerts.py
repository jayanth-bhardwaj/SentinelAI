"""Evaluate live observations in the same transaction as the project write."""

import time
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import defer

from .database import Audit, Incident, Project, visible_to
from .metrics import FEATURES

LIVE = {
    "request",
    "business",
    "log",
    "metric",
    "website",
    "api",
    "aws",
    "github",
    "docker",
    "mysql",
    "pgsql",
    "azure",
    "rds",
}
FRESH_SECONDS = 300
RECOVERY_COUNT = 2


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    failures: bool = True
    latency_ms: float | None = Field(default=2000, gt=0, le=86400000)
    cpu_pct: float | None = Field(default=90, gt=0, le=100)
    memory_pct: float | None = Field(default=90, gt=0, le=100)
    db_pct: float | None = Field(default=None, gt=0, le=100)
    disk_pct: float | None = Field(default=None, gt=0, le=100)
    net_rx_bytes_s: float | None = Field(default=None, gt=0, le=1e15)
    net_tx_bytes_s: float | None = Field(default=None, gt=0, le=1e15)
    value: float | None = Field(default=None, ge=-1e15, le=1e15)
    consecutive: int = Field(default=2, ge=1, le=5)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["acknowledge", "note", "dismiss", "read"]
    note: str = Field(default="", max_length=500)


def rules(project):
    return {**Rules().model_dump(), **(project.alert_rules or {})}


def audit(db, p, action):
    db.add(
        Audit(
            user_id=p.owner_id,
            at=int(time.time()),
            action=f"{action} · Project #{p.id}",
        )
    )


def configure(db, p, body):
    previous = rules(p)
    updated = body.model_dump()
    if previous != updated:
        p.alert_rules = updated
        # Discard partial triggers only for changed rules. Active incidents
        # retain the threshold captured when they opened.
        state = dict(p.alert_state or {})
        for key, tracker in state.items():
            signal = key.split(":")[1]
            if (
                previous[signal] != updated[signal]
                or previous["consecutive"] != updated["consecutive"]
            ):
                state[key] = {**tracker, "bad": 0, "samples": []}
        p.alert_state = state
        audit(db, p, "Updated alert rules")
        db.commit()
    return updated


def signals(metrics):
    if metrics.get("stage") in (
        "payment_error",
        "receipt_failed",
        "paid",
        "receipt_sent",
    ):
        yield (
            "failures",
            metrics["stage"],
            metrics["stage"] in ("payment_error", "receipt_failed"),
        )
    if not metrics.get("expected") and ("status" in metrics or "level" in metrics):
        failed = metrics.get("status", 0) >= 400 or metrics.get("level") in (
            "error",
            "critical",
        )
        description = metrics.get("reason") or metrics.get("level", "")
        if "status" in metrics:
            description = f"HTTP {metrics['status']} {description}".strip()
        yield "failures", description, failed
    for signal in FEATURES:
        if signal in metrics:
            yield signal, metrics[signal], None


def evaluate(db, p, row):
    # All callers hold the project write lock or have just inserted it.
    freshness = 900 if row.origin in {"aws", "azure", "rds"} else FRESH_SECONDS
    if row.origin not in LIVE or not 0 <= row.received - row.observed <= freshness:
        return
    config = rules(p)
    state = dict(p.alert_state or {})
    active = {
        i.signal: i
        for i in db.scalars(
            select(Incident)
            .filter_by(project_id=p.id, origin=row.origin, ended=None)
            .with_for_update()
        )
    }
    max_gap = freshness
    if row.origin == "website":
        from .websites import period

        # Allow one scheduled interval plus 30s of worker/network jitter.
        # Keep the freshness requirement for the reading itself unchanged.
        max_gap = max(max_gap, period(p) + 30)
    for signal, value, failed in signals(row.metrics):
        key = f"{row.origin}:{signal}"
        tracker = state.get(key, {})
        if tracker.get("at", 0) > row.observed:
            continue
        incident = active.get(signal)
        threshold = incident.evidence["threshold"] if incident else config[signal]
        if threshold is None or threshold is False:
            continue
        if (
            signal == "failures"
            and row.origin == "docker"
            and row.metrics.get("level") == "warning"
        ):
            # Starting is inconclusive. Break both streaks and keep open incidents.
            state[key] = {"at": row.observed}
            continue
        breach = failed if failed is not None else value >= threshold
        # Long gaps must not join two unrelated streaks.
        if row.observed - tracker.get("at", 0) > max_gap and row.origin != "github":
            tracker = {}
        bad = tracker.get("bad", 0) + 1 if breach else 0
        good = 0 if breach else tracker.get("good", 0) + 1
        state[key] = {"at": row.observed, "bad": bad, "good": good}
        sample = {"at": row.observed, "value": value, "reading": row.id}
        if not incident and breach:
            state[key]["samples"] = [*tracker.get("samples", []), sample][
                -config["consecutive"] :
            ]
        if incident and not breach and good == 1:
            state[key]["healthy"] = sample
        if not incident:
            if bad < config["consecutive"]:
                continue
            incident = Incident(
                project_id=p.id,
                origin=row.origin,
                signal=signal,
                severity="Critical" if signal == "failures" else "Warning",
                opened=row.received,
                hits=bad,
                evidence={
                    "threshold": threshold,
                    "trigger": bad,
                    "samples": state[key].pop("samples"),
                    "first": sample,
                    "latest": sample,
                },
            )
            db.add(incident)
            db.flush()
            from .delivery import notify

            notify(db, p, incident, "opened")
            audit(db, p, f"Opened incident #{incident.id} · {signal}")
        elif breach:
            incident.hits += 1
            incident.evidence = {**incident.evidence, "latest": sample}
        elif good >= RECOVERY_COUNT:
            incident.ended = row.received
            incident.outcome = "Recovered"
            incident.unread = True
            incident.evidence = {
                **incident.evidence,
                "healthy": tracker.get("healthy"),
                "recovery": sample,
            }
            from .delivery import notify

            notify(db, p, incident, "recovered")
            audit(db, p, f"Verified recovery for incident #{incident.id}")
    p.alert_state = state


def update(db, p, iid, body, actor=None):
    suffix = f" by {actor}" if actor else ""
    i = db.scalar(select(Incident).filter_by(project_id=p.id, id=iid).with_for_update())
    if not i:
        raise HTTPException(404, "Incident not found.")
    at = int(time.time())
    if body.action in {"acknowledge", "dismiss"} and i.ended is not None:
        raise HTTPException(409, "This incident has already ended.")
    if body.action == "dismiss" and i.origin in {"security", "advisory", "monitor"}:
        raise HTTPException(
            409,
            "Resolve security cases in Operations. Restore reporting to close a silence incident.",
        )
    if body.action == "acknowledge":
        if i.acknowledged is not None:
            raise HTTPException(409, "This incident is already acknowledged.")
        i.acknowledged = at
        i.escalate_at = None
        audit(db, p, f"Acknowledged incident #{iid}{suffix}")
    if body.action in {"note", "dismiss"}:
        if not body.note:
            raise HTTPException(422, "Enter a note or reason first.")
        if len(i.notes) >= 50 and body.action == "note":
            raise HTTPException(409, "This incident already has 50 notes.")
        i.notes = [
            *i.notes,
            {"at": at, "text": body.note, **({"by": actor} if actor else {})},
        ]
        audit(db, p, f"Added note to incident #{iid}{suffix}")
    if body.action == "dismiss":
        i.ended = at
        i.outcome = "Dismissed"
        from .delivery import notify

        notify(db, p, i, "dismissed")
        key = f"{i.origin}:{i.signal}"
        state = dict(p.alert_state or {})
        if i.signal in rules(p):
            state[key] = {"at": state.get(key, {}).get("at", 0)}
        p.alert_state = state
        audit(db, p, f"Dismissed incident #{iid} without verified recovery")
    if not actor or body.action == "acknowledge":
        i.unread = False
    db.commit()
    return {"ok": True}


def feed(db, user, pid=None):
    query = (
        select(Incident, Project.name, Project.ops)
        .join(Project)
        .where(visible_to(user.id) if pid is not None else Project.owner_id == user.id)
    )
    if pid is not None:
        query = query.where(Project.id == pid)
    else:
        query = query.options(defer(Incident.notes), defer(Incident.evidence))
    active = query.where(Incident.ended.is_(None)).order_by(Incident.id.desc())
    recent = (
        query.where(Incident.ended.is_not(None))
        .order_by(Incident.ended.desc(), Incident.id.desc())
        .limit(100 if pid else 50)
    )
    return [
        {
            "id": i.id,
            "project_id": i.project_id,
            "project": name,
            "origin": i.origin,
            "signal": i.signal,
            "opened": i.opened,
            "acknowledged": i.acknowledged,
            "ended": i.ended,
            "status": i.outcome or ("Acknowledged" if i.acknowledged else "Open"),
            "unread": i.unread,
            "severity": i.severity,
            "hits": i.hits,
            "triage": {k: v for k, v in (i.triage or {}).items() if k != "plan"}
            if pid
            else {
                k: v
                for k, v in (i.triage or {}).items()
                if k in {"priority", "escalated"}
            },
            "muted": (cfg or {}).get("mute_from", 0)
            <= time.time()
            < (cfg or {}).get("mute_until", 0),
            **({"evidence": i.evidence, "notes": i.notes} if pid else {}),
        }
        for q in (active, recent)
        for i, name, cfg in db.execute(q)
    ]
