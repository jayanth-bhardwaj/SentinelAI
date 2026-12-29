"""Render only aggregate values and incident metadata. No raw payloads or notes."""

import csv
import io
from datetime import UTC, datetime
from threading import Lock

from .reports import METRICS

lock = Lock()


def stamp(value):
    return (
        datetime.fromtimestamp(value, UTC).strftime("%Y-%m-%d %H:%M:%S")
        if value is not None
        else ""
    )


def safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def csv_bytes(r):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "service_id",
            "service",
            "period",
            "start_utc",
            "end_exclusive_utc",
            "target_pct",
        ]
    )
    writer.writerow(
        [
            r["id"],
            safe(r["service"]),
            r["period"],
            stamp(r["start"]),
            stamp(r["end"]),
            r["target_bp"] / 100 if r["target_bp"] else None,
        ]
    )
    cols = [
        "checks",
        "passed",
        "availability",
        "sla",
        "requests",
        "errors",
        "opened",
        "critical",
        "active",
        "closed",
        "mttd",
        "detected",
        "mttr",
        "resolved",
        "case_count",
    ]
    writer.writerow([k + "_seconds" if k in ("mttd", "mttr") else k for k in cols])
    writer.writerow([r[k] for k in cols])
    if r.get("business") or r.get("expected"):
        writer.writerow(["Expected HTTP outcomes", r["expected"]])
        writer.writerow(["Transaction stage", "Events"])
        writer.writerows(sorted(r["business"].items()))
    writer.writerow([])
    writer.writerow(
        [
            "bucket_utc",
            "samples",
            "checks",
            "passed",
            "opened",
            *METRICS[:-1],
            safe(r["metric_name"]),
        ]
    )
    for b in r["trend"]:
        writer.writerow(
            [
                stamp(b["at"]),
                b["samples"],
                b["checks"],
                b["passed"],
                b["incidents"],
                *[b[k] for k in METRICS],
            ]
        )
    writer.writerow([])
    writer.writerow(
        ["latest_100_ids", "signal", "severity", "opened_utc", "ended_utc", "status"]
    )
    for i in r["cases"]:
        writer.writerow(
            [
                i["id"],
                safe(i["signal"]),
                i["severity"],
                stamp(i["opened"]),
                stamp(i["ended"]),
                safe(i["status"]),
            ]
        )
    return output.getvalue().encode("utf-8-sig")


def pdf_bytes(r):
    # ReportLab's font registry is process-global.
    from pathlib import Path

    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    with lock:
        if "Vera" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(
                    "Vera", str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")
                )
            )
        buf = io.BytesIO()
        c = Canvas(buf, pagesize=(595, 842))
        c.setTitle("SentinelAI service report")

        def line(x, y, value, size=10, color="#1B3046", width=520):
            text = str(value) if value is not None else "–"
            while text and pdfmetrics.stringWidth(text, "Vera", size) > width:
                text = text[:-1]
            c.setFont("Vera", size)
            c.setFillColor(color)
            c.drawString(x, y, text)

        def header(title):
            line(
                36,
                798,
                "SENTINELAI    /    "
                + r["period"].upper()
                + "    /    SERVICE #"
                + str(r["id"]),
                10,
                "#08776A",
            )
            line(36, 763, title, 21)
            line(
                36,
                741,
                stamp(r["start"])
                + "  –  "
                + stamp(r["end"])
                + " UTC  ·  "
                + ("Completed" if r["complete"] else "In progress"),
                10,
            )
            line(
                36,
                23,
                "SentinelAI    /    "
                + str(c.getPageNumber())
                + "    /    Retained data only. Missing samples are unknown.",
                8,
            )

        def row(y, cells, widths, heading=False):
            if heading:
                c.setFillColor("#E7F2F1")
                c.rect(32, y - 5, 531, 17, fill=1, stroke=0)
            x = 36
            for value, w in zip(cells, widths, strict=True):
                line(x, y, value, 8, "#075E55" if heading else "#263B50", w - 3)
                x += w

        header(r["service"])
        target = "None" if not r["target_bp"] else f"{r['target_bp'] / 100:g}%"
        figures = [
            (
                "Check availability",
                f"{r['availability']:g}%"
                if r["availability"] is not None
                else "No checks",
            ),
            ("SLA · " + target, r["sla"]),
            ("Open at period end", r["active"]),
            ("Opened / critical", f"{r['opened']} / {r['critical']}"),
            ("Detection · seconds", r["mttd"]),
            ("Resolution · seconds", r["mttr"]),
        ]
        for n, (label, value) in enumerate(figures):
            x, y = 36 + (n % 3) * 176, 697 - (n // 3) * 62
            line(x, y, label, 10, "#51677B")
            line(x, y - 22, value, 15, "#08776A", 166)
        line(
            36,
            576,
            f"{r['passed']} of {r['checks']} website checks passed   ·   {r['requests']} requests   ·   {r['errors']} request errors   ·   Total arrivals {r['samples']}",
        )
        if r.get("business") or r.get("expected"):
            b = r["business"]
            line(
                36,
                561,
                f"Expected HTTP outcomes {r['expected']}   ·   Orders {b.get('order_created', 0)}   ·   Paid {b.get('paid', 0)}   ·   Declines {b.get('declined', 0)}   ·   Receipts {b.get('receipt_sent', 0)}",
                9,
            )
        line(36, 548, "Service activity and average resource usage", 13)
        widths = [104, 57, 57, 57, 58, 56, 65, 67]
        row(
            524,
            [
                "UTC start",
                "Arrivals",
                "Checks",
                "Passed",
                "CPU %",
                "RAM %",
                "Disk %",
                "Latency ms",
            ],
            widths,
            True,
        )
        for n, b in enumerate(r["trend"]):
            row(
                504 - 13 * n,
                [
                    stamp(b["at"])[5:16],
                    b["samples"],
                    b["checks"],
                    b["passed"],
                    b["cpu_pct"],
                    b["memory_pct"],
                    b["disk_pct"],
                    b["latency_ms"],
                ],
                widths,
            )
        line(
            36,
            80,
            "Availability uses successful website checks divided by all observed checks. SLA uses the current target.",
            8,
        )
        line(
            36,
            65,
            f"Detection uses first recorded evidence to opening ({r['detected']} cases). Resolution uses opening to recovery",
            8,
        )
        line(
            36,
            50,
            f"or resolution ({r['resolved']} cases). Dismissals are excluded. Missing measurements appear as a dash.",
            8,
        )
        for pos in range(0, len(r["cases"]), 31):
            c.showPage()
            header(f"Incident history  /  {len(r['cases'])} of {r['case_count']}")
            widths = [48, 126, 60, 112, 110, 70]
            row(
                703,
                ["Case", "Signal", "Severity", "Opened UTC", "Ended UTC", "Status"],
                widths,
                True,
            )
            for n, i in enumerate(r["cases"][pos : pos + 31]):
                row(
                    680 - n * 20,
                    [
                        i["id"],
                        i["signal"].replace("_", " "),
                        i["severity"],
                        stamp(i["opened"])[:16],
                        stamp(i["ended"])[:16],
                        i["status"],
                    ],
                    widths,
                )
        c.save()
        return buf.getvalue()
