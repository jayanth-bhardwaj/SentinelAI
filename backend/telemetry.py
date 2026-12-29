"""Typed collector envelopes. Never accept a raw log, request body or credential."""

import time
from itertools import groupby
from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import business, projects
from .projects import Payload

Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_./:@{}-]{1,96}$")]
Trace = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,64}$")]


class Record(Payload):
    event_id: str = Field(min_length=1, max_length=96)
    timestamp: int = Field(ge=0, le=253402300799)
    trace_id: Trace | None = None

    @model_validator(mode="after")
    def time_check(self):
        if self.timestamp > time.time() + 300:
            raise ValueError("Future event")
        return self


class RequestSpan(Record):
    kind: Literal["request"]
    route: Label
    method: Literal[
        "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "RPC"
    ] = "GET"
    status: int = Field(ge=100, le=599)
    latency_ms: float = Field(ge=0, le=86400000)
    span_id: Trace | None = None
    parent_span: Trace | None = None

    expected: Literal["signed_out", "card_declined"] | None = None

    @model_validator(mode="after")
    def check_outcome(self):
        if (
            self.expected
            and business.EXPECTED.get((self.method, self.route, self.status))
            != self.expected
        ):
            raise ValueError("Outcome does not match the route and status")
        return self


class Business(Record):
    kind: Literal["business"]
    transaction: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    stage: business.Stage


class Log(Record):
    kind: Literal["log"]
    level: Literal["info", "warning", "error", "critical", "ok"]
    category: Literal[
        "timeout",
        "database",
        "access",
        "availability",
        "capacity",
        "exception",
        "connection",
    ]
    code: Label


class Metric(Record):
    kind: Literal["metric"]
    value: float = Field(ge=-1e15, le=1e15)


class Security(Record):
    kind: Literal["security"]
    event: Literal[
        "auth_failure",
        "auth_success",
        "access_denied",
        "privilege_change",
        "policy_violation",
    ]
    actor: Trace
    zone: Trace | None = None


class Advisory(Record):
    kind: Literal["advisory"]
    package: Label
    installed: Label
    advisory: Label
    fixed: Label | None = None
    severity: Literal["low", "moderate", "high", "critical", "unknown"]


class Packet(Payload):
    events: list[
        Annotated[
            RequestSpan | Business | Log | Metric | Security | Advisory,
            Field(discriminator="kind"),
        ]
    ] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def unique(self):
        if len({e.event_id for e in self.events}) != len(self.events):
            raise ValueError("Repeated ID")
        return self


def store(db, p, body):
    # Preserve the order across different record types and within tied timestamps.
    totals = {"accepted": 0, "duplicates": 0}
    ordered = sorted(body.events, key=lambda e: e.timestamp)
    for kind, events in groupby(ordered, key=lambda e: e.kind):
        result = projects.save_readings(db, p, list(events), kind)
        for key in totals:
            totals[key] += result[key]
    return totals
