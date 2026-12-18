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
