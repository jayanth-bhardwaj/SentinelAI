"""Read-only project investigation. The model cannot query SQL or emit arbitrary claims."""

import re

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import business, model
from .analytics import MIN_HISTORY
from .metrics import FEATURES, Metric


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    incident: int | None = Field(None, gt=0)
    reading: int | None = Field(None, gt=0)
    metric: Metric | None = None


TOPICS = {
    "overview": "Current health, overall summary, status",
    "incidents": "Incidents, recovery, unresolved issues",
    "failures": "HTTP errors, failed checks, failed jobs",
    "anomalies": "Unusual readings, spikes, outliers",
    "latency_ms": "Response times or slow requests",
    "cpu_pct": "Processor utilization",
    "memory_pct": "Memory consumption",
    "db_pct": "Database connection utilization",
    "disk_pct": "Disk space used",
    "net_rx_bytes_s": "Incoming traffic",
    "net_tx_bytes_s": "Outgoing traffic",
    "value": "Custom value or run duration",
    "other": "Outside service monitoring",
}
LABEL = {
    "latency_ms": "Latency",
    "cpu_pct": "CPU",
    "memory_pct": "Memory",
    "db_pct": "Database connections",
    "disk_pct": "Disk usage",
    "net_rx_bytes_s": "Network received",
    "net_tx_bytes_s": "Network sent",
    "value": "Custom value",
    "failures": "Failed check",
}
UNITS = {
    "latency_ms": " ms",
    "cpu_pct": "%",
    "memory_pct": "%",
    "db_pct": "%",
    "disk_pct": "%",
    "net_rx_bytes_s": " B/s",
    "net_tx_bytes_s": " B/s",
    "value": "",
    "failures": "",
}
STEPS = {
    "latency_ms": {
        "upstream": "Compare upstream response times and request volume in the same window.",
        "release": "Compare the first slow reading with deployment times and configuration changes.",
    },
    "cpu_pct": {
        "load": "Compare request volume and background jobs with the affected CPU samples.",
        "capacity": "Check available CPU capacity and any container throttling during this interval.",
    },
    "memory_pct": {
        "trend": "Check whether memory returns to its earlier range after load falls.",
        "capacity": "Compare the process working set with the host or container memory limit.",
    },
    "db_pct": {
        "pool": "Compare connection pool size and idle sessions with the database connection limit.",
        "trend": "Compare connection use with request volume and long-running transactions.",
    },
    "disk_pct": {
        "growth": "Compare disk usage with recent log growth, backups and retention schedules.",
        "capacity": "Check free space on the monitored volume and review its growth trend.",
    },
    "net_rx_bytes_s": {
        "load": "Compare inbound traffic with request volume and scheduled downloads.",
        "interface": "Check interface counters and compare the same sampling interval.",
    },
    "net_tx_bytes_s": {
        "load": "Compare outbound traffic with scheduled exports and backup jobs.",
        "interface": "Review the reporting host’s network throughput and interface capacity.",
    },
    "value": {
        "units": "Verify the measurement units and compare the same operating period.",
        "change": "Check whether the source or workload changed near this reading.",
    },
    "failures": {
        "status": "Review the reported status and the service logs for the matching time.",
        "release": "Compare the first failure with recent changes to the service or its dependencies.",
    },
    "github": {
        "job": "Review the failed workflow step and compare it with the last successful run.",
        "change": "Check for changes to dependencies, runner images and workflow configuration.",
    },
    "docker": {
        "health": "Review the container health check and restart history.",
        "limits": "Compare the container’s CPU and memory limits with recent load.",
    },
}


def keyword(query):
    q = query.lower()
    for key, pattern in [
        ("cpu_pct", r"\b(cpu|processor)\b"),
        ("memory_pct", r"\b(memory|ram)\b"),
        (
            "db_pct",
            r"\b(database connections?|connections?|db pool|connection pool|sessions?)\b",
        ),
        ("disk_pct", r"\b(disk|storage|filesystem|volume)\b"),
        ("net_rx_bytes_s", r"\b(received|incoming|inbound|ingress|download|rx)\b"),
        ("net_tx_bytes_s", r"\b(sent|outgoing|outbound|egress|upload|tx)\b"),
        ("value", r"how long.*\b(jobs?|workflows?|builds?|runs?)\b"),
        ("latency_ms", r"latency|slow|response time"),
        ("value", r"custom|duration"),
        ("incidents", r"incident|recover|acknowledg"),
        ("failures", r"error|fail|http|down"),
        ("anomalies", r"unusual|anomal|spike|outlier|abnormal"),
        ("overview", r"health|summar|overview|status|wrong|changed|problem|happened"),
    ]:
        if re.search(pattern, q):
            return key
    return None


def number(v):
    return f"{v:,.5g}" if isinstance(v, (float, int)) else str(v)


def investigate(query, rows, incidents, analysis, metric_name):
    by_id = {r.id: r for r in rows}
    match = re.search(r"\bincident\s*#?\s*([0-9]+)", query.question, re.IGNORECASE)
    iid = query.incident or (int(match[1]) if match else None)
    selected = next((i for i in incidents if i["id"] == iid), None)
    if iid is not None and selected is None:
        raise HTTPException(
            404, "Incident not found in this project's current history."
        )
    if query.reading and query.reading not in by_id:
        raise HTTPException(404, "Reading not found in this project's current history.")
    linked_id = None
    facts = []
    citations = []
    used = False

    def answer(headline, step, limit):
        return {
            "headline": headline,
            "incident": linked_id,
            "facts": facts,
            "sources": citations,
            "next": step,
            "limit": limit,
            "engine": model.MODEL_NAME if used else "Local evidence search",
        }

    if not rows and not selected:
        return answer(
            "No observations yet.",
            "Connect a source or import timestamped readings.",
            "There is no project evidence to investigate.",
        )

    def cite(rid, origin, at, detail):
        if not any(c["reading"] == rid for c in citations):
            citations.append(
                {"reading": rid, "origin": origin, "at": at, "detail": detail}
            )

    def label(k):
        return metric_name if k == "value" else LABEL[k]

    def show(k, v):
        return number(v) + UNITS[k]

    def describe(row):
        m = row.metrics
        details = [label(k) + " " + show(k, m[k]) for k in FEATURES if k in m]
        if "category" in m:
            details.append("Category · " + m["category"])
        if "status" in m:
            details.append(f"HTTP {m['status']}")
        if "level" in m:
            details.append(m.get("reason", m["level"]))
        cite(row.id, row.origin, row.observed, " · ".join(details))

    def failure(row):
        if row.origin == "request":
            return business.failed(row.metrics)
        return row.metrics.get("status", 0) >= 400 or row.metrics.get("level") in (
            "critical",
            "error",
        )

    active = [i for i in incidents if i["ended"] is None]
    findings = [x for x in analysis["findings"] if x["review"] != "expected"]
    topic = query.metric or keyword(query.question)
    if not selected and not query.reading and not topic:
        inferred = model.choose(
            query.question, TOPICS, "Identify the monitoring topic."
        )
        used = inferred is not None
        topic = inferred or "other"
    if topic == "other":
        return answer(
            "I can investigate this project’s monitoring data.",
            "Ask about latency, CPU, memory, disk, inbound or outbound traffic, unusual readings, failures or an incident number.",
            "I cannot inspect other accounts or change your services.",
        )
    if topic == "overview" and not active and any(failure(r) for r in rows[:10]):
        facts.append("No open incidents. The ten most recent arrivals include errors.")
        topic = "failures"
    if not selected and (topic == "incidents" or (topic == "overview" and active)):
        selected = (
            max(incidents, key=lambda i: i["ended"] or i["opened"], default=None)
            if topic == "incidents"
            else active[0]
        )
        if not selected:
            return answer(
                "No incidents in the current history.",
                "Review alert thresholds under Incidents.",
                "An absence of incidents does not establish availability.",
            )
    limitation = "These observations can suggest where to look. They do not establish a root cause."
    anchor = None
    feature = None
    origin = None
    if selected:
        i = selected
        linked_id = i["id"]
        anchor = by_id.get(i["evidence"]["latest"]["reading"])
        feature = i["signal"]
        origin = i["origin"]
        ev = i["evidence"]
        headline = f"Incident #{i['id']} · {label(feature)} · {i['status']}"
        threshold = (
            "a failed check or error"
            if feature == "failures"
            else f"{label(feature)} at or above {show(feature, ev['threshold'])}"
        )
        facts.append(
            f"The rule required {threshold}. It triggered after {ev['trigger']} consecutive observations and recorded {i['hits']} breaches in total."
        )
        for sample in [
            *ev.get("samples", [ev["first"]]),
            ev["latest"],
            ev.get("healthy"),
            ev.get("recovery"),
        ]:
            if sample:
                cite(
                    sample["reading"],
                    origin,
                    sample["at"],
                    label(feature) + " · " + show(feature, sample["value"]),
                )
        if i["status"] == "Recovered":
            facts.append(
                "Two healthy readings from the same source confirmed recovery."
            )
        elif i["ended"]:
            facts.append("The owner dismissed the incident. Recovery was not verified.")
        else:
            facts.append(
                "Recovery is still unverified. Check the next two measurements for this signal."
            )
    elif topic == "failures":
        outcomes = [r for r in rows if "status" in r.metrics or "level" in r.metrics]
        if not outcomes:
            return answer(
                "No check results are available.",
                "Send an HTTP status or outcome level with each reading.",
                "Numeric measurements alone cannot establish whether a check failed.",
            )
        failed = [r for r in outcomes if failure(r)]
        headline = f"{len(failed)} failures in {len(outcomes)} reported outcomes"
        if not failed:
            describe(outcomes[0])
            return answer(
                headline,
                "Check the reporting interval and the latest source status.",
                "Only records with an HTTP status or outcome count here.",
            )
        anchor = failed[0]
        feature = "failures"
        origin = failed[0].origin
        for r in failed[:3]:
            describe(r)
        facts.append(
            "The evidence shows the most recently received failures. Imports may describe past events."
        )
    else:
        if topic == "overview":
            facts.append(
                f"Across the latest {len(rows)} records, {len(active)} incidents are active and {len(findings)} unusual measurements remain after review."
            )
        if query.reading:
            findings = [
                f for f in analysis["findings"] if f["reading"] == query.reading
            ]
        if topic in FEATURES:
            findings = [f for f in findings if f["metric"] == topic]
        if query.reading and not findings:
            describe(by_id[query.reading])
            return answer(
                "The selected reading has no current finding.",
                "Refresh ML Analytics to see the latest comparison.",
                "A rolling baseline can change as new samples arrive.",
            )
        if (
            topic in FEATURES
            and re.search(
                r"\b(now|latest|current|peak)\b", query.question, re.IGNORECASE
            )
            and not query.reading
        ):
            findings = []
        if findings:
            if topic == "anomalies" and len(findings) > 1:
                facts.append(
                    f"Found {len(findings)} unusual measurements after review. "
                    "This explanation covers the most recent flagged reading."
                )
            f = findings[0]
            feature, origin = f["metric"], f["origin"]
            row = by_id[f["reading"]]
            anchor = row
            headline = f"{label(feature)} reached {show(feature, f['value'])} against a median of {show(feature, f['median'])}"
            if f["reason"] == "forest":
                explanation = (
                    "Isolation Forest and the robust baseline both flagged the change."
                    if f["baseline_flagged"]
                    else "Only Isolation Forest flagged the change. The baseline threshold was not reached."
                )
            else:
                explanation = (
                    "The value was at least six robust scale units from its baseline."
                )
            facts.append(
                f"The comparison used {f['training']} earlier readings from the same source. {explanation}"
            )
            describe(row)
            related = [
                label(x["metric"])
                for x in analysis["findings"]
                if x["reading"] == row.id
                and x["metric"] != feature
                and x["review"] != "expected"
            ]
            if related:
                facts.append(
                    "Other unusual metrics in that reading include "
                    + ", ".join(related)
                    + "."
                )
            if failure(row):
                facts.append("The same reading also recorded an error.")
            if f["review"] == "expected":
                facts.append("The project owner marked this change as expected.")
        elif topic in FEATURES:
            feature = topic
            values = [
                r for r in rows if feature in r.metrics and r.observed is not None
            ]
            if not values:
                return answer(
                    "No dated " + label(feature) + " readings.",
                    "Send this metric with a timestamp.",
                    "The current data cannot answer that question.",
                )
            row = max(values, key=lambda r: (r.observed, r.id))
            origin = row.origin
            series = [r for r in values if r.origin == origin]
            peak = max(series, key=lambda r: r.metrics[feature])
            describe(row)
            describe(peak)
            headline = (
                f"Latest {label(feature)} · {show(feature, row.metrics[feature])}"
            )
            facts.append(
                f"The peak was {show(feature, peak.metrics[feature])} across {len(series)} dated measurements from that source."
            )
            if len(series) <= MIN_HISTORY and not any(
                s["metric"] == feature and s["origin"] == origin and s["tested"]
                for s in analysis["series"]
            ):
                facts.append("The detector is still learning the baseline.")
        else:
            count = sum(s["tested"] for s in analysis["series"])
            describe(rows[0])
            headline = (
                f"No outstanding anomalies across {count} scored measurements."
                if count
                else "More dated measurements are needed."
            )
            return answer(
                headline,
                "Review the ML Analytics tab for source coverage.",
                f"Each metric needs {MIN_HISTORY} earlier samples before scoring. Error codes are evaluated separately by incident rules.",
            )
    if origin == "file" or origin.endswith("-log"):
        limitation = "This is historical snapshot evidence. It cannot confirm current service health or a root cause."
    key = origin if origin in ("github", "docker") else feature
    options = STEPS[key]
    if anchor:
        if not linked_id:
            for incident in incidents:
                evidence = incident["evidence"]
                if incident["origin"] == origin and anchor.id in {
                    s["reading"]
                    for s in [*evidence.get("samples", []), evidence["latest"]]
                }:
                    linked_id = incident["id"]
                    facts.append(
                        f"Reading #{anchor.id} is also evidence for incident #{linked_id} ({incident['status']})."
                    )
                    break
        m = anchor.metrics
        status = m.get("status", 0)
        reason = m.get("reason")
        if status in (502, 503, 504):
            facts.append(
                f"HTTP {status} in reading #{anchor.id} points to service availability or an upstream dependency. Compare gateway and application logs before assigning a cause."
            )
            options = {
                "upstream": "Check dependency availability and upstream timeouts during the failed requests.",
                "capacity": "Compare request volume and worker capacity with nearby successful requests.",
            }
        elif status in (401, 403):
            facts.append(
                f"Reading #{anchor.id} shows an access rejection. A permission or authentication requirement could explain it."
            )
            options = {
                "access": "Confirm the endpoint is intended to accept this request and review its access policy.",
                "changes": "Review recent authentication configuration changes with the service owner.",
            }
        elif reason in {"dns", "tls", "timeout", "connection", "address"}:
            facts.append(
                f"Reading #{anchor.id} reported a {reason} problem before an HTTP response was available."
            )
            options = {
                "network": "Review DNS resolution, certificate validity and routing for this endpoint.",
                "compare": "Compare the failed check with availability reports from the service owner.",
            }
        elif (
            feature == "latency_ms"
            and anchor.observed
            and ("cpu_pct" in m or "memory_pct" in m)
        ):
            peers = [
                r
                for r in rows
                if r.origin == origin
                and r.observed
                and 0 < anchor.observed - r.observed <= 900
                and "latency_ms" in r.metrics
            ]
            peers.sort(key=lambda r: r.observed, reverse=True)
            for k in ("cpu_pct", "memory_pct"):
                prior = next((r for r in peers if k in r.metrics), None)
                if (
                    prior
                    and k in m
                    and m[k] >= 80
                    and m[k] - prior.metrics[k] >= 15
                    and m[feature] > prior.metrics[feature]
                ):
                    describe(prior)
                    facts.append(
                        f"{label(k)} rose from {show(k, prior.metrics[k])} to {show(k, m[k])} alongside slower responses. Resource pressure is one possible explanation."
                    )
                    options = STEPS[k]
                    break
    # Limit inference to one call per question. A topic inferred by Qwen
    # already determines the first applicable check for that signal.
    if used:
        return answer(headline, next(iter(options.values())), limitation)
    choice = model.choose(
        query.question,
        options,
        f"Choose a check for {feature} from {origin}.",
    )
    used = choice is not None
    return answer(
        headline, options.get(choice, next(iter(options.values()))), limitation
    )
