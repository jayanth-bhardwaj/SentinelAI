"""Repository recommendations, safe instrumentation and recovery."""

import asyncio
import io
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)

from backend import discovery
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member
from backend.tests.test_operations import project, send
from frontend.public import sentinel_agent as agent
from frontend.public import sentinel_discover as inventory
from frontend.public import sentinel_store as store


def test_local(tmp_path):
    (tmp_path / "requirements.txt").write_text("FastAPI\npsycopg[binary]\n")
    (tmp_path / "worker.py").touch()
    (tmp_path / "ignored").write_text('{"dependencies":{"react":"1"}}')
    (tmp_path / "package.json").symlink_to(tmp_path / "ignored")
    assert inventory.local(tmp_path) == {
        "technologies": ["FastAPI", "PostgreSQL", "Worker"],
        "partial": False,
    }


def test_discover_and_review(engine, monkeypatch):
    import base64

    calls = []
    sha = "a" * 40

    def fetch(req, timeout):
        calls.append(req.full_url)
        if "/trees/" in req.full_url:
            data = {
                "tree": [
                    {
                        "path": p,
                        "type": "blob",
                        "size": 50,
                        "mode": "100644",
                        "sha": sha,
                    }
                    for p in [
                        "package.json",
                        "other.txt",
                        "app/orders.py",
                        ".github/workflows/build.yml",
                        "node_modules/package.json",
                    ]
                ]
            }
        else:
            data = {
                "encoding": "base64",
                "content": base64.b64encode(
                    b'{"dependencies":{"react":"18"}}'
                ).decode(),
                "sha": sha,
            }
        return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(
        discovery, "build_opener", lambda *_: SimpleNamespace(open=fetch)
    )
    c = member()
    route = "/api/discovery/github"
    assert (
        c.post(
            route, json={"provider": "github", "target": "https://user@example.invalid"}
        ).status_code
        == 422
    )
    info = c.post(route, json={"provider": "github", "target": "owner/work"}).json()
    assert info == {
        "technologies": ["GitHub Actions", "Orders", "React"],
        "partial": False,
    }
    assert len(calls) == 2 and calls[1].endswith(sha)
    path = "/api/discovery/setup"
    root = {"kind": "api", "name": "Store"}
    assert c.post(path, json={"services": [root, root]}).status_code == 409
    assert (
        c.post(
            path,
            json={
                "services": [
                    root,
                    {
                        "name": "Bad",
                        "kind": "api",
                        "connector": {"provider": "pgsql", "target": "db"},
                    },
                ]
            },
        ).status_code
        == 422
    )
    assert not c.get("/api/dashboard").json()["services"]
    result = c.post(
        path,
        json={
            "services": [
                root,
                {
                    "kind": "server",
                    "name": "Database",
                    "connector": {"provider": "pgsql", "target": "db"},
                },
            ]
        },
    ).json()
    assert result[1]["parent_id"] == result[0]["id"]
    assert result[0]["environment"] == "staging"


def test_wire(engine):
    c = member()
    path, h = project(c)
    msg = ExportTraceServiceRequest()
    span = msg.resource_spans.add().scope_spans.add().spans.add()
    span.trace_id = b"a" * 16
    span.span_id = b"b" * 8
    span.kind = 2
    span.start_time_unix_nano = time.time_ns()
    span.end_time_unix_nano = span.start_time_unix_nano + 1200000
    span.attributes.add(key="http.route").value.string_value = "/orders/{id}"
    span.attributes.add(key="http.response.status_code").value.int_value = 200
    span.attributes.add(key="secret").value.string_value = "private-value"
    headers = {**h, "content-type": "application/x-protobuf"}
    for _ in range(2):
        result = c.post("/v1/traces", headers=headers, content=msg.SerializeToString())
        assert result.status_code == 200
        assert (
            ExportTraceServiceResponse.FromString(
                result.content
            ).partial_success.rejected_spans
            == 0
        )
    rows = c.get(path + "/explore").json()["rows"]
    assert len(rows) == 1 and rows[0]["trace_id"] == span.trace_id.hex()
    assert "private-value" not in str(rows)
    assert c.post("/v1/traces", content=b"\xff", headers=headers).status_code == 400
    span.kind = 1
    response = c.post("/v1/traces", headers=headers, content=msg.SerializeToString())
    assert (
        ExportTraceServiceResponse.FromString(
            response.content
        ).partial_success.rejected_spans
        == 1
    )


def test_correlate_and_classify(engine):
    c = member()
    path, h = project(c)
    s = c.post(
        path + "/services",
        json={"project": {"kind": "other", "name": "Ledger"}, "environment": "staging"},
    ).json()
    child = "/api/projects/" + str(s["id"])
    ledger = {"Authorization": "Bearer " + c.post(child + "/key").json()["key"]}
    event = {
        "kind": "request",
        "method": "GET",
        "route": "/auth/me",
        "status": 401,
        "latency_ms": 12,
        "expected": "signed_out",
        "trace_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "timestamp": int(time.time()),
    }
    assert send(c, h, dict(event, event_id="bad", status=500)).status_code == 422
    assert (
        send(c, h, *[dict(event, event_id=str(i)) for i in range(2)]).json()["accepted"]
        == 2
    )
    assert not c.get(path).json()["incidents"]
    ordinary = {k: v for k, v in event.items() if k != "expected"}
    send(c, h, dict(ordinary, event_id="3"), dict(ordinary, event_id="4", status=502))
    assert c.get(path + "/window").json()["errors"] == 2
    assert c.get(path + "/reports").json()["report"]["expected"] == 2
    summary = c.post(path + "/copilot", json={"question": "How many HTTP failures?"})
    assert summary.json()["headline"] == "2 failures in 4 reported outcomes"
    assert c.get(path).json()["incidents"]
    row = (
        4,
        datetime.now(UTC),
        "payment",
        "success",
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "77",
    )
    paid = store.project(row, b"x" * 32)
    sent = store.project((5, row[1], "job_receipt", "completed", None, "77"), b"x" * 32)
    assert paid["transaction"] == sent["transaction"]
    assert send(c, ledger, paid, sent).json()["accepted"] == 2
    assert send(c, ledger, sent).json()["duplicates"] == 1
    assert send(c, ledger, dict(paid, email="x")).status_code == 422
    query = "/explore?all_services=true&transaction=" + paid["transaction"]
    assert len(c.get(path + query).json()["rows"]) == 2
    assert member().get(path + query).status_code == 404
    assert (
        len(
            c.get(
                path
                + "/explore?all_services=true&trace=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            ).json()["rows"]
        )
        == 5
    )
    assert c.get(child + "/window").json()["business"] == {"paid": 1, "receipt_sent": 1}
    assert "receipt_sent,1" in c.get(child + "/reports?output=csv").text
    assert c.get(child + "/reports?output=pdf").content.startswith(b"%PDF")


def test_durable_queue(tmp_path, monkeypatch):
    path = tmp_path / "events.sqlite"

    async def app(scope, receive, send):
        scope["route"] = SimpleNamespace(path="/auth/me")
        await send({"type": "http.response.start", "status": 401})

    async def send_message(message):
        assert message["status"] == 401

    monitor = agent.Monitor(app, path, "store")
    asyncio.run(
        monitor(
            {"type": "http", "method": "GET", "path": "/sensitive"}, None, send_message
        )
    )
    monkeypatch.setenv("SENTINEL_INGEST", "http://127.0.0.1/api/ingest")
    monkeypatch.setenv("SENTINEL_KEY", "sai_fake")
    db = agent.database(path)
    agent.bind(db, "requests")

    def offline(packet):
        assert packet["events"][0]["expected"] == "signed_out"
        assert "sensitive" not in str(packet)
        raise ConnectionError

    with pytest.raises(ConnectionError):
        agent.drain(db, offline)
    db.close()
    db = agent.database(path)
    with pytest.raises(SystemExit):
        agent.bind(db, "another")
    monkeypatch.setattr(agent, "CAPACITY", 1)
    assert not agent.enqueue(path, {"kind": "metric"})
    assert agent.state(db, "dropped") == "1"
    assert agent.drain(db, lambda packet: None) == 1
    assert agent.drain(db, lambda packet: None) == 0
    db.close()


def test_soak_requires_elapsed_time_delivery_and_recovery():
    from deploy.soak import summary

    evidence = {"depth": 0, "delivered": 121}
    rows = [
        {"at": t, "requests": evidence, "store": evidence, "ok": True}
        for t in range(1, 86402, 60)
    ]
    assert not summary(rows[:10], 24)["complete"]
    assert summary(rows, 24)["passed"]
    assert not summary([rows[0], rows[-1]], 24)["passed"]
    rows[-1]["requests"] = {"depth": 1, "delivered": 121}
    assert not summary(rows, 24)["passed"]
    rows[2]["ok"] = False
    assert summary(rows, 24)["failures"] == 1


def test_session_check_with_cookie_is_not_expected(tmp_path):
    path = tmp_path / "signed.sqlite"

    async def app(scope, receive, send):
        scope["route"] = SimpleNamespace(path="/auth/me")
        await send({"type": "http.response.start", "status": 401})

    async def respond(message):
        assert message["status"] == 401

    monitor = agent.Monitor(app, path, "store")
    asyncio.run(
        monitor(
            {
                "type": "http",
                "method": "GET",
                "headers": [(b"cookie", b"session=private")],
            },
            None,
            respond,
        )
    )
    db = agent.database(path)
    data = db.execute("SELECT event FROM queue").fetchone()[0]
    assert "expected" not in data and "private" not in data
    db.close()
