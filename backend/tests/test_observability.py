import json
import logging
import time
from secrets import token_urlsafe

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy.orm import Session

from backend import observability as obs
from backend.database import Project
from backend.tests.test_api import client, member
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_operations import project


def test_metrics_hidden_and_scoped(engine, tmp_path, monkeypatch):
    c = member()
    project(c)
    path = "/internal/metrics"
    monkeypatch.delenv("SENTINEL_METRICS_TOKEN_FILE", raising=False)
    assert c.get(path).status_code == 404
    assert c.get("/api/admin/health").status_code == 403
    key = token_urlsafe(36)
    config = tmp_path / "token"
    config.write_text(key)
    config.chmod(0o600)
    monkeypatch.setenv("SENTINEL_METRICS_TOKEN_FILE", str(config))
    assert c.get(path, headers={"Authorization": "Bearer invalid"}).status_code == 404
    with Session(engine) as db:
        p = db.get(Project, 1)
        p.training_due = 1
        p.auto_train = False
        p.next_check = int(time.time()) - 240
        db.commit()
    headers = {"Authorization": "Bearer " + key}
    response = c.get(path, headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert key not in response.text and "Checkout" not in response.text
    samples = [
        s for f in text_string_to_metric_families(response.text) for s in f.samples
    ]
    assert any(s.name == "sentinel_jobs_overdue" and s.value == 1 for s in samples)
    due = {s.labels["queue"]: s.value for s in samples if s.name == "sentinel_jobs_due"}
    assert due["Website checks"] == 1 and due["Training"] == 0
    config.chmod(0o644)
    assert c.get(path, headers=headers).status_code == 404


def test_telemetry_never_uses_user_controlled_labels(engine, monkeypatch, caplog):
    monkeypatch.setenv("SENTINEL_JSON_LOGS", "1")
    provider = TracerProvider()
    sink = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(sink))
    monkeypatch.setattr(obs, "tracer", provider.get_tracer("test"))
    value = token_urlsafe(20)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        r = client().get(
            "/api/private-" + value + "?q=" + value,
            headers={"authorization": "Bearer " + value},
        )
    spans = sink.get_finished_spans()
    provider.shutdown()
    assert len(spans) == 1 and spans[0].name == "sentinel.api"
    assert dict(spans[0].attributes) == {"http.response.status_code": r.status_code}
    records = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == "uvicorn.error"
    ]
    assert records[-1]["group"] == "api"
    assert value not in str(records) + spans[0].to_json()


def test_private_trace_destination(monkeypatch):
    monkeypatch.setenv("SENTINEL_TRACE_ENDPOINT", "http://untrusted.example/v1/traces")
    with pytest.raises(RuntimeError), obs.tracing():
        pass
    monkeypatch.setenv("SENTINEL_TRACE_ENDPOINT", "http://127.0.0.1:4318/v1/traces")
    original = obs.tracer
    with obs.tracing():
        assert obs.tracer is not original
    assert obs.tracer is original


def test_resource_failure_and_heartbeat(engine, monkeypatch):
    def unavailable(*args):
        raise OSError

    monkeypatch.setattr(obs, "process_stats", unavailable)
    monkeypatch.setattr(obs.shutil, "disk_usage", unavailable)
    monkeypatch.delenv("SENTINEL_WORKERS", raising=False)
    monkeypatch.setattr(obs, "embedded_beat", 100)
    with Session(engine) as db:
        result = obs.resources(db, 105)
        assert result["worker"] == "Embedded" and result["heartbeat_age"] == 5
        assert result["rss_bytes"] is None and result["disk_available"] is None
        assert obs.resources(db, 161)["worker"] == "Unavailable"
