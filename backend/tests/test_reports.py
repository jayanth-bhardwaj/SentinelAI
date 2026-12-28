"""Calendar reporting, access, exports and offline delivery contracts."""

import time
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from backend import reports
from backend.database import Incident, Observation, Project, ReportSchedule
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member
from backend.tests.test_operations import project


def test_periods():
    leap = int(datetime(2024, 2, 29, tzinfo=UTC).timestamp())
    start, end = reports.bounds("monthly", leap)
    assert end - start == 29 * 86400
    start, end = reports.bounds("weekly", leap)
    assert (
        end - start == 7 * 86400 and datetime.fromtimestamp(start, UTC).weekday() == 0
    )


def test_evidence_and_downloads(engine):
    c = member()
    root, _ = project(c)
    path = root + "/reports"
    assert member().get(path + "?output=csv").status_code == 404
    assert c.get(path).json()["report"]["availability"] is None
    start, end = reports.bounds("daily", time.time() - 86400)
    with Session(engine) as db:
        db.get(Project, 1).name = "=untrusted"
        for at, metrics in [
            (start, {"status": 200, "cpu_pct": 32}),
            (end - 1, {"level": "error"}),
            (end, {"status": 200}),
        ]:
            db.add(
                Observation(
                    project_id=1,
                    received=at,
                    event_key=str(at),
                    origin="website",
                    metrics=metrics,
                )
            )
        for n, (outcome, ended) in enumerate(
            [
                ("Recovered", start + 110),
                ("Dismissed", start + 90),
                ("Resolved", end + 1),
            ]
        ):
            db.add(
                Incident(
                    project_id=1,
                    signal="failures",
                    origin="api",
                    severity="Critical",
                    hits=1,
                    opened=start + 10,
                    ended=ended,
                    outcome=outcome,
                    evidence={"samples": [{"at": start + 2}], "private": "hidden"},
                )
            )
        db.commit()
    assert c.post(
        root + "/report-settings", json={"cadence": "off", "target_bp": 9990}
    ).is_success
    url = path + f"?anchor={start}"
    r = c.get(url).json()["report"]
    assert r["availability"] == 50 and r["sla"] == "Below target" and r["samples"] == 2
    assert (
        r["active"] == 1
        and r["opened"] == 3
        and r["resolved"] == 1
        and r["mttr"] == 100
        and r["mttd"] == 8
    )
    assert r["averages"]["cpu_pct"] == 32
    pdf = c.get(url + "&output=pdf")
    assert pdf.content.startswith(b"%PDF-") and b"%%EOF" in pdf.content
    csv = c.get(url + "&output=csv").text
    assert "'=untrusted" in csv and "hidden" not in csv
    assert c.get(path + "?period=yearly").status_code == 422


def test_retry_and_cancel(engine, monkeypatch):
    c = member()
    path = project(c)[0] + "/report-settings"
    monkeypatch.setenv("SENTINEL_DESTINATIONS", "{}")
    assert c.post(path, json={"cadence": "weekly"}).status_code == 409
    monkeypatch.setenv("SENTINEL_DESTINATIONS", '{"1":{"email":"ops@example.invalid"}}')
    monkeypatch.setenv("SENTINEL_SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setenv("SENTINEL_SMTP_FROM", "service@example.invalid")
    assert c.post(path, json={"cadence": "weekly"}).is_success
    assert not reports.send_due(engine)

    def fail(msg):
        raise OSError

    monkeypatch.setattr(reports.delivery, "send_mail", fail)
    for attempt in [1, 2]:
        with Session(engine) as db:
            cfg = db.get(ReportSchedule, 1)
            cfg.due = cfg.boundary = reports.bounds("weekly", time.time())[0]
            db.commit()
        if attempt == 2:
            sent = []
            monkeypatch.setattr(reports.delivery, "send_mail", sent.append)
        assert reports.send_due(engine)
        assert not reports.send_due(engine)
        with Session(engine) as db:
            assert db.get(ReportSchedule, 1).state == (
                "retry" if attempt == 1 else "scheduled"
            )
    assert len(sent) == 1 and len(list(sent[0].iter_attachments())) == 2
    assert c.post(path, json={"cadence": "off"}).json()["due"] is None
