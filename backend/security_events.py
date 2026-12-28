"""Defensive detections for explicitly reported application events."""

from sqlalchemy import select

from .alerts import audit
from .database import Incident, Observation
from .delivery import notify


def detect(db, row, policy):
    m = row.metrics
    if row.origin == "advisory":
        return (
            "dependency",
            m["severity"] in ("high", "critical"),
            f"{m['package']} {m['installed']} · {m['advisory']}",
            [row],
        )
    event = m["event"]
    minutes = policy.get("window", 5)
    after = policy.get("login_after", 3)
    if event in ("privilege_change", "policy_violation"):
        return event, event == "policy_violation", event.replace("_", " "), [row]
    # Match only opaque actor aliases in this service. Exclude stale, future and unrelated events.
    q = select(Observation).where(
        Observation.project_id == row.project_id,
        Observation.origin == "security",
        Observation.id < row.id,
        Observation.observed <= row.observed,
        Observation.observed >= row.observed - minutes * 60,
        Observation.received >= Observation.observed,
        Observation.received <= Observation.observed + 300,
        Observation.metrics["actor"].as_string() == m["actor"],
    )

    def recent(action, count):
        return list(
            db.scalars(
                q.where(Observation.metrics["event"].as_string() == action)
                .order_by(Observation.observed.desc(), Observation.id.desc())
                .limit(count)
            )
        )

    if event == "auth_success":
        successes = recent(event, 1)
        prev = successes[0] if successes else None
        failures = recent("auth_failure", after)
        if len(failures) == after and (
            not prev
            or (prev.observed, prev.id) < (failures[-1].observed, failures[-1].id)
        ):
            return (
                "login_after_failures",
                True,
                f"Sign-in following {after} failures",
                [*reversed(failures), row],
            )
        if (
            prev
            and m.get("zone")
            and prev.metrics.get("zone")
            and m["zone"] != prev.metrics["zone"]
        ):
            return (
                "zone_change",
                False,
                f"Sign-in zone changed within {minutes} minutes",
                [prev, row],
            )
    else:
        threshold = (
            policy.get("failures", 5)
            if event == "auth_failure"
            else policy.get("denials", 3)
        )
        previous = recent(event, threshold - 1)
        if len(previous) == threshold - 1:
            return (
                event,
                event == "auth_failure",
                f"{threshold} {event.replace('_', ' ')} events in {minutes} minutes",
                [*reversed(previous), row],
            )
    return None


def evaluate(db, p, row):
    if not 0 <= row.received - row.observed <= 300:
        return
    match = detect(db, row, p.response_policy or {})
    if not match:
        return
    signal, critical, label, rows = match
    m = row.metrics
    identity = label if row.origin == "advisory" else m["actor"]
    active = select(Incident).filter_by(
        project_id=p.id, signal=signal, origin=row.origin, ended=None
    )
    i = db.scalar(active.where(Incident.evidence["subject"].as_string() == identity))
    samples = [
        {"at": x.observed, "reading": x.id, "value": x.metrics.get("event", label)}
        for x in rows
    ]
    if i:
        i.hits += 1
        i.evidence = {**i.evidence, "latest": samples[-1]}
        if row.origin == "advisory":
            i.evidence = {**i.evidence, "advisory": m}
            if critical and i.severity != "Critical":
                i.severity = "Critical"
                i.unread = True
                notify(db, p, i, "upgraded")
        return
    evidence = {
        "first": samples[0],
        "latest": samples[-1],
        "samples": samples,
        "subject": identity,
        "reason": label,
        "threshold": len(rows),
        "trigger": len(rows),
    }
    if row.origin == "advisory":
        evidence["advisory"] = m
    i = Incident(
        project_id=p.id,
        origin=row.origin,
        signal=signal,
        severity="Critical" if critical else "Warning",
        opened=row.received,
        hits=len(samples),
        evidence=evidence,
    )
    db.add(i)
    db.flush()
    notify(db, p, i, "opened")
    audit(db, p, f"Opened security case #{i.id} · {signal}")
