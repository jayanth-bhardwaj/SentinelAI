"""Owner-controlled onboarding and OTLP/HTTP JSON projection."""

import math
import time
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import func, select

from . import operations, projects, telemetry
from .database import Observation, Project


class Bulk(projects.Payload):
    services: list[operations.Service] = Field(min_length=1, max_length=20)
    preview: bool = True


def onboard(db, user, pid, body):
    projects.require_member(user, True)
    db.refresh(user, with_for_update=True)
    projects.require_member(user, True)
    root = projects.owned(db, user, pid, True)
    if user.suspended or root.parent_id:
        raise HTTPException(409, "Choose a root project you own.")
    existing = list(db.scalars(select(Project.name).where(Project.owner_id == user.id)))
    names = {n.casefold() for n in existing}
    if len(existing) + len(body.services) > (user.project_limit or 50):
        raise HTTPException(409, "This would exceed the account service quota.")
    for item in body.services:
        p = item.project
        if p.website or p.records:
            raise HTTPException(
                422, "Configure websites and files individually after creation."
            )
        if p.connector and p.kind != (
            "delivery" if p.connector.provider == "github" else "server"
        ):
            raise HTTPException(
                422, "Match each connector to the required service type."
            )
        if p.name.casefold() in names:
            raise HTTPException(409, "Choose unique service names.")
        names.add(p.name.casefold())
    if body.preview:
        return {"count": len(body.services)}
    result = [
        projects.insert_project(db, user, i.project, pid, i.environment)
        for i in body.services
    ]
    db.commit()
    return {"created": result}


class Measure(projects.Payload):
    name: str = Field(min_length=1, max_length=48, pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]*$")


def define(db, user, pid, body):
    p = projects.owned(db, user, pid, True)
    if p.connector or db.scalar(
        select(func.count()).select_from(Observation).filter_by(project_id=pid)
    ):
        raise HTTPException(409, "Define a custom metric on an empty, unbound service.")
    p.metric_name = body.name
    projects.record(db, p, "Defined custom metric")
    db.commit()
    return projects.describe(p)


def validate(db, user, pid, body):
    p = projects.owned(db, user, pid, True)
    if p.connector and (
        p.connector["target"] != body.target or p.connector["provider"] != body.provider
    ):
        raise HTTPException(409, "This project already has another source.")
    if p.kind != ("delivery" if body.provider == "github" else "server"):
        raise HTTPException(422, "Choose a compatible resource type.")
    latest = max(row.timestamp for row in body.records)
    return {
        "samples": len(body.records),
        "latest": latest,
        "fresh": 0 <= time.time() - latest <= 900,
        "failure": any(row.level == "error" for row in body.records),
    }


Signal = Literal["traces", "logs", "metrics"]
FORMATS = {
    "traces": ("resourceSpans", "scopeSpans", "spans", "rejectedSpans"),
    "logs": ("resourceLogs", "scopeLogs", "logRecords", "rejectedLogRecords"),
    "metrics": ("resourceMetrics", "scopeMetrics", "metrics", "rejectedDataPoints"),
}


def entries(signal, body):
    resource, scope, field, _ = FORMATS[signal]
    for batch in body[resource]:
        for group in batch[scope]:
            for entry in group[field]:
                if signal != "metrics":
                    yield "", entry
                else:
                    for kind in (
                        "gauge",
                        "sum",
                        "histogram",
                        "exponentialHistogram",
                        "summary",
                    ):
                        if kind in entry:
                            for point in entry[kind]["dataPoints"]:
                                yield entry["name"] if kind == "gauge" else None, point


def project_event(signal, label, record, metric_name):
    # Never persist resource attributes, raw log bodies, headers or query strings.
    attrs = {a["key"]: a["value"] for a in record.get("attributes", [])}
    trace = record.get("traceId", "").lower() or None
    at = int(record["startTimeUnixNano" if signal == "traces" else "timeUnixNano"])
    common = {"timestamp": at // 10**9, "trace_id": trace}

    def identity(*parts):
        return sha256(repr((signal, at, trace, *parts)).encode()).hexdigest()

    if signal == "traces":
        if record.get("kind") not in (2, "SPAN_KIND_SERVER") or not trace:
            raise ValueError
        span = record["spanId"].lower()
        status = attrs.get(
            "http.response.status_code", attrs.get("http.status_code", {})
        )
        method = attrs.get("http.request.method", attrs.get("http.method", {}))
        return telemetry.RequestSpan(
            **common,
            kind="request",
            event_id=identity(span),
            route=attrs["http.route"]["stringValue"],
            status=int(status["intValue"]),
            method=method.get("stringValue", "RPC"),
            latency_ms=(int(record["endTimeUnixNano"]) - at) / 1e6,
            span_id=span,
            parent_span=record.get("parentSpanId", "").lower() or None,
        )
    if signal == "metrics":
        if label != metric_name or attrs:
            raise ValueError
        value = float(record.get("asDouble", record.get("asInt")))
        if not math.isfinite(value):
            raise ValueError
        return telemetry.Metric(
            **common, kind="metric", event_id=identity(label), value=value
        )
    severity = int(record["severityNumber"])
    if not 1 <= severity <= 24:
        raise ValueError
    level = (
        "critical"
        if severity >= 21
        else "error"
        if severity >= 17
        else "warning"
        if severity >= 13
        else "info"
    )
    code = attrs.get("sentinel.code", {}).get("stringValue", "OTLP")
    category = attrs.get("sentinel.category", {}).get("stringValue", "exception")
    return telemetry.Log(
        **common,
        kind="log",
        event_id=identity(record.get("spanId"), code, category, severity),
        level=level,
        category=category,
        code=code,
    )


def receive(db, auth, signal, body):
    p = projects.authenticate_source(db, auth)
    if isinstance(body, bytes):
        from .otlp_wire import decode

        body = decode(signal, body)
    rejected = 0
    events = []
    try:
        for n, (label, row) in enumerate(entries(signal, body)):
            if n >= 256:
                raise HTTPException(413, "Send up to 256 records at a time.")
            try:
                events.append(project_event(signal, label, row, p.metric_name))
            except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
                rejected += 1
    except (KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid OTLP JSON envelope.") from None
    totals = {"accepted": 0, "duplicates": 0}
    ordered = sorted(events, key=lambda e: e.timestamp)
    for start in range(0, len(ordered), 30):
        seen = {}
        batch = ordered[start : start + 30]
        for entry in batch:
            seen.setdefault(entry.event_id, entry)
        result = telemetry.store(db, p, telemetry.Packet(events=list(seen.values())))
        totals["accepted"] += result["accepted"]
        totals["duplicates"] += result["duplicates"] + len(batch) - len(seen)
    projects.record_delivery(db, p, totals, "otlp/1", rejected)
    db.commit()
    if rejected:
        return {
            "partialSuccess": {
                FORMATS[signal][-1]: str(rejected),
                "errorMessage": "Unsupported or invalid records. Check the SentinelAI collector guide.",
            }
        }
    return {}
