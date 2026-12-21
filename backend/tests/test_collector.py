from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from frontend.public import sentinel_collector as collector


def test_host_rates_and_counter_reset(monkeypatch):
    times = iter([0, 2, 3, 5])
    monkeypatch.setattr(collector.time, "monotonic", lambda: next(times))
    counters = iter(
        [
            SimpleNamespace(bytes_sent=40, bytes_recv=10),
            SimpleNamespace(bytes_sent=2, bytes_recv=50),
            None,
            None,
        ]
    )
    probe = SimpleNamespace(
        cpu_percent=lambda interval: 55,
        virtual_memory=lambda: SimpleNamespace(percent=15),
        disk_usage=lambda path: SimpleNamespace(percent=61),
        net_io_counters=lambda nowrap: next(counters),
    )
    result = collector.host_sample(probe, "/")
    assert result == {
        "cpu_pct": 55,
        "memory_pct": 15,
        "disk_pct": 61,
        "net_rx_bytes_s": 20,
    }
    assert collector.host_sample(probe, "/") == {
        "cpu_pct": 55,
        "memory_pct": 15,
        "disk_pct": 61,
    }


def test_delivery_reuses_event_id_and_accepts_duplicate(monkeypatch):
    sent = []
    delays = []

    def deliver(req, timeout):
        sent.append(req.data)
        if len(sent) == 1:
            raise TimeoutError()
        if len(sent) == 2:
            raise HTTPError(req.full_url, 503, "offline", {}, None)
        return BytesIO(b'{"accepted":0,"duplicates":1}')

    monkeypatch.setattr(collector.client, "open", deliver)
    monkeypatch.setattr(collector.time, "sleep", delays.append)
    collector.send("https://example.org/api/ingest", "sai_test", {"disk_pct": 30})
    assert len(set(sent)) == 1 and delays == [2, 4]


def test_delivery_stops_on_rejection(monkeypatch):
    def reject(req, timeout):
        raise HTTPError(req.full_url, 401, "unauthorized", {}, None)

    monkeypatch.setattr(collector.client, "open", reject)
    with pytest.raises(SystemExit, match="HTTP 401"):
        collector.send(
            "https://example.org/api/ingest", "sai_test", {"cpu_pct": 55}, True
        )
