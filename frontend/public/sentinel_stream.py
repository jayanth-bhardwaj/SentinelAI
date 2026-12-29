"""Send one authorized service's structured events or numeric measurements.

Save with sentinel_connect.py. Use one service key per resource. The collector
never forwards free-text messages, request bodies, span attributes or tokens.
"""

import argparse
import hashlib
import json
import math
import os
import re
import socket
import sys
import time
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

if __package__:
    from .sentinel_connect import NoRedirect, ProviderTimeout, database, push, run
else:
    from sentinel_connect import NoRedirect, ProviderTimeout, database, push, run


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def fetch(url, token=None):
    p = urlsplit(url)
    if (
        not p.hostname
        or p.username
        or p.fragment
        or not (
            p.scheme == "https"
            or (p.scheme == "http" and p.hostname in {"127.0.0.1", "localhost", "::1"})
        )
    ):
        raise ValueError
    headers = {"Authorization": "Bearer " + token} if token else {}
    with build_opener(NoRedirect).open(Request(url, headers=headers), timeout=12) as r:
        return json.loads(r.read(2 * 1024 * 1024))


def gauge(source, target, at):
    if source == "prometheus":
        base = os.environ["SENTINEL_PROMETHEUS"].rstrip("/")
        if "?" in base:
            raise ValueError
        result = fetch(
            base + "/api/v1/query?" + urlencode({"query": target}),
            os.getenv("SENTINEL_PROM_TOKEN"),
        )
        rows = result["data"]["result"]
        if len(rows) != 1:
            raise ValueError
        return float(rows[0]["value"][1])
    if source == "kubernetes":
        if not re.fullmatch(
            r"[a-z0-9][a-z0-9-]{0,62}/[a-z0-9][a-z0-9.-]{0,252}", target
        ):
            raise ValueError
        ns, name = target.split("/")
        result = json.loads(
            run("kubectl", "get", "pod", name, "--namespace", ns, "-o", "json")
        )
        return sum(c["restartCount"] for c in result["status"]["containerStatuses"])
    if source == "redis":
        if not re.fullmatch(r"[a-z_]{1,48}", target):
            raise ValueError
        host = os.environ["SENTINEL_REDIS_HOST"]
        port = str(int(os.getenv("SENTINEL_REDIS_PORT", "6379")))
        if host not in ("localhost", "::1", "127.0.0.1"):
            # Require hostname-verified TLS for remote Redis.
            import redis

            client = redis.Redis(
                host=host,
                port=int(port),
                password=os.getenv("REDISCLI_AUTH"),
                ssl=True,
                ssl_check_hostname=True,
                ssl_ca_certs=os.environ["SENTINEL_REDIS_CA"],
                socket_timeout=8,
                socket_connect_timeout=8,
            )
            try:
                return float(client.info()[target])
            finally:
                client.close()
        result = run("redis-cli", "-h", host, "-p", port, "--raw", "INFO")
        return float(
            dict(line.split(":", 1) for line in result.splitlines() if ":" in line)[
                target
            ]
        )
    if source in ("mysql", "pgsql"):
        return database(target, source, active=True)
    raise ValueError


def gcp(target, at):
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]:[0-9]{1,25}", target):
        raise ValueError
    project, instance = target.split(":")
    iso = lambda t: datetime.fromtimestamp(t, UTC).isoformat().replace("+00:00", "Z")
    params = {
        "filter": f'metric.type="compute.googleapis.com/instance/cpu/utilization" AND resource.labels.instance_id="{instance}"',
        "interval.endTime": iso(at),
        "interval.startTime": iso(at - 900),
        "view": "FULL",
    }
    data = fetch(
        "https://monitoring.googleapis.com/v3/projects/"
        + project
        + "/timeSeries?"
        + urlencode(params),
        run("gcloud", "auth", "print-access-token"),
    )
    point = data["timeSeries"][0]["points"][0]
    when = int(datetime.fromisoformat(point["interval"]["endTime"]).timestamp())
    return {
        "timestamp": when,
        "cpu_pct": 100 * point["value"]["doubleValue"],
        "event_id": digest("gcp", target, when),
    }


def sample(source, target):
    at = int(time.time())
    ident = digest(source, target, at)
    if source == "gcp":
        return gcp(target, at)
    if source == "tcp":
        host, port = target.rsplit(":", 1)
        start = time.monotonic()
        try:
            with socket.create_connection((host, int(port)), timeout=8):
                pass
        except OSError:
            sample = {"level": "error", "category": "connection"}
        else:
            sample = {
                "level": "ok",
                "latency_ms": round(1000 * (time.monotonic() - start), 2),
            }
        return {"timestamp": at, "event_id": ident, **sample}
    value = gauge(source, target, at)
    if not math.isfinite(value):
        raise ValueError
    return {
        "events": [
            {"event_id": ident, "kind": "metric", "timestamp": at, "value": value}
        ]
    }


def otlp(payload):
    """Map OTLP JSON server spans. Only route templates and numeric outcomes leave the host."""
    for resource in payload["resourceSpans"]:
        for scope in resource["scopeSpans"]:
            for span in scope["spans"]:
                if span.get("kind") not in (2, "SPAN_KIND_SERVER"):
                    continue
                fields = {
                    a["key"]: next(iter(a["value"].values()))
                    for a in span.get("attributes", [])
                    if a.get("value")
                }
                status = fields.get(
                    "http.response.status_code", fields.get("http.status_code")
                )
                route = fields.get("http.route")
                if not status or not route:
                    continue
                if not re.fullmatch(r"[a-zA-Z0-9_./:@{}-]{1,96}", route):
                    continue
                start = int(span["startTimeUnixNano"])
                event = {
                    "kind": "request",
                    "event_id": digest(span["traceId"], span["spanId"]),
                    "trace_id": span["traceId"].lower(),
                    "span_id": span["spanId"].lower(),
                    "route": route,
                    "timestamp": start // 10**9,
                    "method": fields.get(
                        "http.request.method", fields.get("http.method", "RPC")
                    ),
                    "status": int(status),
                    "latency_ms": (int(span["endTimeUnixNano"]) - start) / 10**6,
                }
                if span.get("parentSpanId"):
                    event["parent_span"] = span["parentSpanId"].lower()
                yield event


def advisories(report, at):
    """Map existing OSV-Scanner JSON reports. No dependency probing or package changes."""
    for result in report["results"]:
        for row in result.get("packages", []):
            pkg = row["package"]
            for issue in row.get("vulnerabilities", []):
                risk = (
                    issue.get("database_specific", {})
                    .get("severity", "unknown")
                    .lower()
                )
                risk = {"medium": "moderate"}.get(risk, risk)
                if risk not in {"critical", "high", "moderate", "low"}:
                    risk = "unknown"
                yield {
                    "kind": "advisory",
                    "package": pkg["name"],
                    "installed": pkg["version"],
                    "advisory": issue["id"],
                    "severity": risk,
                    "event_id": digest(pkg["name"], pkg["version"], issue["id"], at),
                    "timestamp": at,
                }


allowed = {
    "business": {"transaction", "stage"},
    "request": {
        "expected",
        "method",
        "route",
        "latency_ms",
        "status",
        "span_id",
        "parent_span",
    },
    "log": {"level", "category", "code"},
    "metric": {"value"},
    "security": {"event", "actor", "zone"},
    "advisory": {"package", "advisory", "installed", "fixed", "severity"},
}


def structured(event):
    keep = {"kind", "timestamp", "trace_id", "event_id"} | allowed[event["kind"]]
    return {k: event[k] for k in keep if k in event}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        choices=[
            "jsonl",
            "otlp",
            "osv",
            "tcp",
            "gcp",
            "kubernetes",
            "redis",
            "prometheus",
            "mysql",
            "pgsql",
        ],
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="host:port, project:instance-id, namespace/pod, Redis field, PromQL expression or database alias",
    )
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument(
        "--watch", action="store_true", help="Repeat a numeric or availability sample"
    )
    parser.add_argument(
        "--outbox", help="Optional private SQLite file for delivery recovery"
    )
    parser.add_argument(
        "--buffer", help="Private SQLite file for up to 1,000 offline reports"
    )
    args = parser.parse_args()
    if args.outbox and args.buffer:
        parser.error("Choose either --outbox or --buffer.")
    stdin = args.source in {"otlp", "jsonl", "osv"}
    if (
        args.interval < 10
        or (stdin and (args.watch or args.target))
        or (not stdin and not args.target)
    ):
        parser.error(
            "Use stdin without a target or watch flag. For polling choose a target and an interval of at least 10 seconds."
        )
    box = None

    def deliver(payload):
        push(payload, continuous="buffer" if args.buffer else args.watch)

    if args.outbox or args.buffer:
        if __package__:
            from .sentinel_outbox import Outbox
        else:
            from sentinel_outbox import Outbox
        if args.buffer:
            if __package__:
                from .sentinel_outbox import Buffer
            else:
                from sentinel_outbox import Buffer
        box = (Buffer if args.buffer else Outbox)(
            args.outbox or args.buffer, [args.source, args.target]
        )
        if box.resume(deliver) and not stdin and not args.watch:
            return

    def send(payload):
        if box:
            box.send(payload, deliver)
        else:
            deliver(payload)

    if stdin:
        if args.source == "osv":
            for event in advisories(json.load(sys.stdin), int(time.time())):
                send({"events": [event]})
        else:
            for line in sys.stdin:
                if not line.strip():
                    continue
                data = json.loads(line)
                for event in (
                    otlp(data) if args.source == "otlp" else [structured(data)]
                ):
                    send({"events": [event]})
        if args.buffer:
            box.finish()
        return
    while True:
        try:
            if args.buffer:
                box.resume(deliver)
            send(sample(args.source, args.target))
        except (ProviderTimeout, OSError):
            if not args.watch:
                raise
            print("Source unavailable. Retrying on next interval.", file=sys.stderr)
        if not args.watch:
            if args.buffer:
                box.finish()
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - suppress sensitive provider diagnostics
        raise SystemExit(
            "Check source settings, input format, provider permissions and connectivity."
        ) from None
