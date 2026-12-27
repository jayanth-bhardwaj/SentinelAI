import json

from frontend.public import sentinel_connect as connector


def test_cloudwatch_metrics(monkeypatch):
    def run(*args):
        assert args[:3] == ("aws", "cloudwatch", "get-metric-statistics")
        assert "Name=InstanceId,Value=i-12345678" in args
        return json.dumps(
            {
                "Datapoints": [
                    {
                        "Timestamp": "2026-05-04T10:30:00+00:00",
                        "Average": 72.563,
                        "Unit": "Percent",
                    }
                ]
            }
        )

    monkeypatch.setattr(connector, "run", run)
    (sample,) = connector.aws("us-east-1:i-12345678")
    assert sample["cpu_pct"] == 72.563 and sample["event_id"] == "cpu-" + str(
        sample["timestamp"]
    )


def test_github_runs(monkeypatch):
    data = {
        "workflow_runs": [
            {
                "id": 45,
                "run_attempt": 2,
                "conclusion": "failure",
                "run_started_at": "2026-05-04T10:30:00Z",
                "updated_at": "2026-05-04T10:30:30Z",
                "name": "private",
            },
            {"conclusion": "cancelled"},
        ]
    }
    monkeypatch.setattr(connector, "run", lambda *args: json.dumps(data))
    (r,) = connector.github("owner/name")
    assert (
        r["level"] == "error"
        and r["value"] == 30
        and r["event_id"] == "run-45-2"
        and "name" not in r
    )


def test_docker_cpu_and_health(monkeypatch):
    data = iter(["running healthy", "4", "125.0% 28.2%", "exited"])
    monkeypatch.setattr(connector, "run", lambda *args: next(data))
    (r,) = connector.docker("checkout")
    assert r["cpu_pct"] == 31.25 and r["level"] == "ok" and r["memory_pct"] == 28.2
    assert connector.docker("checkout")[0]["level"] == "error"


def test_provider_delivery_recovers_without_resampling(monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace
    from urllib.error import HTTPError

    payloads, waits = [], []
    monkeypatch.setenv("SENTINEL_INGEST", "https://example.org/api/ingest")
    monkeypatch.setenv("SENTINEL_KEY", "sai_testing")

    def deliver(req, timeout):
        payloads.append(req.data)
        if len(payloads) == 1:
            raise HTTPError(req.full_url, 503, "offline", {"Retry-After": "5"}, None)
        if len(payloads) < 8:
            raise TimeoutError
        return BytesIO(b'{"accepted":1,"duplicates":1}')

    monkeypatch.setattr(
        connector, "build_opener", lambda _: SimpleNamespace(open=deliver)
    )
    monkeypatch.setattr(connector.time, "sleep", waits.append)
    connector.push({"records": [{"event_id": "a"}, {"event_id": "b"}]}, continuous=True)
    assert len(set(payloads)) == 1
    assert waits == [5, 4, 8, 16, 32, 60, 60]


def test_provider_delivery_stops_on_rejection_bad_receipt_or_retry_limit(monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace
    from urllib.error import HTTPError

    import pytest

    monkeypatch.setenv("SENTINEL_INGEST", "https://example.org/api/ingest")
    monkeypatch.setenv("SENTINEL_KEY", "sai_testing")
    waits = []
    monkeypatch.setattr(connector.time, "sleep", waits.append)
    report = {"records": [{"event_id": "a"}]}

    def deliver(req, timeout):
        if response == 401:
            raise HTTPError(req.full_url, 401, "rejected", {}, None)
        if response == 503:
            raise TimeoutError
        return BytesIO(b'{"accepted":0,"duplicates":0}')

    monkeypatch.setattr(
        connector, "build_opener", lambda _: SimpleNamespace(open=deliver)
    )
    for response, expected in [
        (401, "HTTP 401"),
        (200, "Unexpected"),
        (503, "three attempts"),
    ]:
        with pytest.raises(SystemExit, match=expected):
            connector.push(report, continuous=response != 503)
    assert waits == [2, 4]


def test_slow_provider_recovers_in_watch_mode(monkeypatch):
    import subprocess

    import pytest

    def run(*args, **kwargs):
        if not waits:
            raise subprocess.TimeoutExpired(args, 35)
        return subprocess.CompletedProcess(args, 0, stdout="exited")

    waits = []
    monkeypatch.setattr(
        connector.sys, "argv", ["collector", "docker", "web", "--push", "--watch"]
    )
    monkeypatch.setattr(connector.subprocess, "run", run)
    monkeypatch.setattr(connector.time, "sleep", waits.append)

    def delivered(report, continuous):
        assert continuous and report["records"][0]["level"] == "error"
        raise KeyboardInterrupt

    monkeypatch.setattr(connector, "push", delivered)
    with pytest.raises(KeyboardInterrupt):
        connector.main()
    assert waits == [60]
