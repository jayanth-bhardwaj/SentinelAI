"""Collector acceptance, source scoping, onboarding rollback and disk replay."""

import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import Observation
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member
from backend.tests.test_operations import project
from frontend.public.sentinel_outbox import Buffer


def test_onboarding(engine):
    c = member()
    path, _ = project(c)
    items = [
        {"environment": "production", "project": {"kind": "server", "name": name}}
        for name in ("One", "Two")
    ]
    route = path + "/bulk-services"
    assert c.post(route, json={"services": items}).json() == {"count": 2}
    assert (
        c.post(
            route, json={"services": items + [items[0]], "preview": False}
        ).status_code
        == 409
    )
    assert len(c.get("/api/dashboard").json()["services"]) == 1
    assert member().post(route, json={"services": items}).status_code == 404
    assert (
        len(c.post(route, json={"services": items, "preview": False}).json()["created"])
        == 2
    )
    now = int(time.time())
    report = {
        "provider": "docker",
        "target": "test",
        "records": [
            {"timestamp": now, "event_id": "stats-" + str(now), "level": "error"}
        ],
    }
    assert c.post("/api/projects/2/validate-connector", json=report).json()["failure"]
    assert not c.get("/api/projects/2").json()["project"]["connector"]


def test_otlp(engine):
    c = member()
    path, h = project(c)
    assert c.post(path + "/metric", json={"name": "queue.count"}).is_success
    now = time.time_ns()
    traces = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "kind": 2,
                                "traceId": "abc",
                                "spanId": "123",
                                "startTimeUnixNano": str(now - 1000000),
                                "endTimeUnixNano": str(now),
                                "attributes": [
                                    {
                                        "key": "http.route",
                                        "value": {"stringValue": "/api/{id}"},
                                    },
                                    {
                                        "key": "http.response.status_code",
                                        "value": {"intValue": "200"},
                                    },
                                ],
                            }
                        ]
                    }
                ]
            }
        ]
    }
    assert c.post("/v1/traces", json=traces).status_code == 401
    for _ in range(2):
        assert c.post("/v1/traces", headers=h, json=traces).json() == {}
    metrics = {
        "resourceMetrics": [
            {
                "scopeMetrics": [
                    {
                        "metrics": [
                            {
                                "name": k,
                                "gauge": {
                                    "dataPoints": [
                                        {"timeUnixNano": str(now), "asInt": "8"}
                                    ]
                                },
                            }
                            for k in ("queue.count", "other")
                        ]
                    }
                ]
            }
        ]
    }
    response = c.post("/v1/metrics", headers=h, json=metrics)
    assert response.json()["partialSuccess"]["rejectedDataPoints"] == "1"
    logs = {
        "resourceLogs": [
            {
                "scopeLogs": [
                    {
                        "logRecords": [
                            {
                                "severityNumber": 17,
                                "timeUnixNano": str(now),
                                "body": {"stringValue": "private"},
                            }
                        ]
                    }
                ]
            }
        ]
    }
    assert c.post("/v1/logs", headers=h, json=logs).json() == {}
    assert c.post("/v1/logs", headers=h, json={}).status_code == 400
    assert c.post(path + "/metric", json={"name": "new"}).status_code == 409
    stats = c.get("/api/dashboard").json()["services"][0]["collector"]
    assert stats["accepted"] == 3 and stats["duplicates"] == stats["rejected"] == 1
    with Session(engine) as db:
        rows = list(db.scalars(select(Observation.metrics)))
        assert len(rows) == 3 and "private" not in str(rows)


def test_fifo_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_INGEST", "https://example.test/api/ingest")
    monkeypatch.setenv("SENTINEL_KEY", "sai_test")

    def offline(_):
        raise ConnectionError

    file = tmp_path / "queue.db"
    box = Buffer(file, "one")
    for i in range(3):
        box.send({"id": i}, offline)
    box.db.close()
    with pytest.raises(SystemExit):
        Buffer(file, "two")
    seen = []
    restarted = Buffer(file, "one")
    restarted.resume(seen.append)
    restarted.finish()
    assert seen == [{"id": 0}, {"id": 1}, {"id": 2}]
