"""Read one authorized source using its local CLI. Default output is a private JSON report."""

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderTimeout(Exception):
    """A read-only provider command timed out before producing a sample."""


def run(*command):
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "AWS_PAGER": ""}
    env = {k: v for k, v in env.items() if not k.startswith("SENTINEL_")}
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            check=True,
            text=True,
            timeout=35,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise ProviderTimeout from None
    except FileNotFoundError:
        raise SystemExit(
            f"Install {command[0]} and check that it is on PATH."
        ) from None
    except (subprocess.SubprocessError, OSError):
        raise SystemExit(
            f"{command[0]} request failed. Check access, resource name and local CLI configuration."
        ) from None
    return result.stdout.strip()


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp())


def github(target):
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", target
    ) or target.split("/")[1] in {".", ".."}:
        raise SystemExit("Use an owner/repository name.")
    data = json.loads(
        run(
            "gh",
            "api",
            "--hostname",
            "github.com",
            f"repos/{target}/actions/runs?status=completed&per_page=30",
        )
    )
    return github_samples(data)


def github_samples(data):
    readings = []
    for job in data["workflow_runs"]:
        outcome = job.get("conclusion")
        if outcome not in {
            "failure",
            "timed_out",
            "success",
            "startup_failure",
            "action_required",
        }:
            continue
        at = epoch(job["updated_at"])
        sample = {
            "timestamp": at,
            "event_id": f"run-{int(job['id'])}-{int(job['run_attempt'])}",
            "level": "ok" if outcome == "success" else "error",
        }
        if job.get("run_started_at"):
            seconds = at - epoch(job["run_started_at"])
            if seconds >= 0:
                sample["value"] = seconds
        readings.append(sample)
    return readings


def aws(target, rds=False):
    if rds:
        if not re.fullmatch(
            r"[a-z]{2}(?:-[a-z]+)+-[0-9]:[a-zA-Z][a-zA-Z0-9-]{0,62}", target
        ):
            raise SystemExit("Use an AWS region and RDS instance identifier.")
    else:
        if not re.fullmatch(
            r"[a-z]{2}(?:-[a-z]+)+-\d:i-(?:[a-f0-9]{8}|[a-f0-9]{17})", target
        ):
            raise SystemExit(
                "Use an AWS region and instance ID, e.g. us-east-1:i-0123456789abcdef0."
            )
    region, instance = target.split(":")
    end = int(time.time())

    def iso(at):
        return datetime.fromtimestamp(at, UTC).isoformat()

    data = json.loads(
        run(
            "aws",
            "cloudwatch",
            "get-metric-statistics",
            "--region",
            region,
            "--namespace",
            "AWS/RDS" if rds else "AWS/EC2",
            "--metric-name",
            "CPUUtilization",
            "--dimensions",
            ("Name=DBInstanceIdentifier,Value=" if rds else "Name=InstanceId,Value=")
            + instance,
            "--statistics",
            "Average",
            "--period",
            "300",
            "--start-time",
            iso(end - 7200),
            "--end-time",
            iso(end),
            "--output",
            "json",
        )
    )
    return [
        {
            "timestamp": epoch(point["Timestamp"]),
            "event_id": "cpu-" + str(epoch(point["Timestamp"])),
            "cpu_pct": percent(point["Average"]),
        }
        for point in data["Datapoints"]
    ]


def azure(target):
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,89}:[A-Za-z0-9][A-Za-z0-9_-]{0,48}", target
    ):
        raise SystemExit("Use a resource group and VM name separated by a colon.")
    group, vm = target.split(":")
    end = int(time.time())
    data = json.loads(
        run(
            "az",
            "monitor",
            "metrics",
            "list",
            "--resource-group",
            group,
            "--resource-type",
            "Microsoft.Compute/virtualMachines",
            "--resource",
            vm,
            "--metrics",
            "Percentage CPU",
            "--interval",
            "PT5M",
            "--aggregation",
            "Average",
            "--start-time",
            datetime.fromtimestamp(end - 7200, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "--end-time",
            datetime.fromtimestamp(end, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "--output",
            "json",
            "--only-show-errors",
        )
    )
    return [
        {
            "timestamp": epoch(p.get("timeStamp") or p.get("timestamp")),
            "event_id": "cpu-" + str(epoch(p.get("timeStamp") or p.get("timestamp"))),
            "cpu_pct": percent(p["average"]),
        }
        for metric in data["value"]
        for series in metric.get("timeseries", metric.get("timeSeries", []))
        for p in series["data"]
        if p.get("average") is not None
    ]


def database(target, provider, *, active=False):
    """Use local configuration only. An alias can never supply a DSN or SQL."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", target):
        raise SystemExit("Use a short database alias.")
    if os.getenv("SENTINEL_DB_ALIAS") != target:
        raise SystemExit("Set SENTINEL_DB_ALIAS to the selected project alias.")
    host = os.getenv("SENTINEL_DB_HOST")
    user = os.getenv("SENTINEL_DB_USER")
    name = os.getenv("SENTINEL_DB_NAME")
    if not all([host, user, name]):
        raise SystemExit("Set SENTINEL_DB_HOST, SENTINEL_DB_NAME and SENTINEL_DB_USER.")
    remote = host not in ("localhost", "127.0.0.1", "::1") and not (
        provider == "pgsql" and host.startswith("/")
    )
    ca = os.getenv("SENTINEL_DB_CA")
    if remote and not ca:
        raise SystemExit("Set SENTINEL_DB_CA to the trusted CA file for remote TLS.")
    port = int(os.getenv("SENTINEL_DB_PORT") or (3306 if provider == "mysql" else 5432))
    if not 1 <= port <= 65535:
        raise SystemExit("Choose a valid database port.")
    cfg = {
        "host": host,
        "port": port,
        "user": user,
        "password": os.getenv("SENTINEL_DB_PASSWORD"),
        "connect_timeout": 5,
    }
    try:
        if provider == "mysql":
            import pymysql

            started = time.monotonic()

            with (
                pymysql.connect(
                    **cfg,
                    database=name,
                    read_timeout=6,
                    write_timeout=6,
                    ssl_ca=ca,
                    ssl_verify_cert=bool(ca),
                    ssl_verify_identity=bool(ca),
                ) as conn,
                conn.cursor() as cur,
            ):
                if active:
                    cur.execute("SHOW GLOBAL STATUS LIKE 'Threads_running'")
                    return int(cur.fetchone()[1])
                cur.execute("SHOW GLOBAL STATUS LIKE 'Threads_connected'")
                used = int(cur.fetchone()[1])
                cur.execute("SELECT @@GLOBAL.max_connections")
                limit = int(cur.fetchone()[0])
        else:
            import psycopg

            started = time.monotonic()

            with psycopg.connect(
                **cfg,
                dbname=name,
                sslmode="verify-full" if ca else "disable",
                sslrootcert=ca,
                options="-c statement_timeout=5000 -c default_transaction_read_only=on",
            ) as conn:
                if active:
                    return int(
                        conn.execute(
                            "SELECT count(*) FROM pg_stat_activity WHERE state='active' AND pid<>pg_backend_pid()"
                        ).fetchone()[0]
                    )
                used, limit = conn.execute(
                    "SELECT count(*), current_setting('max_connections')::int FROM pg_stat_activity WHERE backend_type = 'client backend'"
                ).fetchone()
    except ImportError:
        raise SystemExit("Install the database driver shown in Connect.") from None
    except Exception:  # noqa: BLE001 - driver exceptions may contain secrets
        print(
            "Database check failed. Verify availability, TLS and the monitoring account.",
            file=sys.stderr,
            flush=True,
        )
        if active:
            raise SystemExit("No activity sample available.") from None
        data = {"level": "error"}
    else:
        data = {
            "level": "ok",
            "db_pct": percent(min(100, 100 * used / limit)),
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
        }
    at = int(time.time())
    return [{"event_id": f"db-{at}", "timestamp": at, **data}]


def percent(value):
    number = float(str(value).strip().removesuffix("%"))
    if not math.isfinite(number) or not 0 <= number <= 100:
        raise ValueError
    return round(number, 3)


def docker(target):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", target):
        raise SystemExit("Use one container name or ID.")
    state = run(
        "docker",
        "inspect",
        "--type",
        "container",
        "--format",
        "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}",
        target,
    ).split()
    level = "error"
    sample = {}
    if state[0] == "running":
        level = (
            "error"
            if "unhealthy" in state
            else "warning"
            if "starting" in state
            else "ok"
        )
        cores = int(run("docker", "info", "--format", "{{.NCPU}}"))
        cpu, mem = run(
            "docker",
            "stats",
            "--no-stream",
            "--format",
            "{{.CPUPerc}} {{.MemPerc}}",
            target,
        ).split()
        sample["cpu_pct"] = percent(float(cpu.removesuffix("%")) / cores)
        sample["memory_pct"] = percent(mem)
    at = int(time.time())
    return [{"event_id": "stats-" + str(at), "timestamp": at, "level": level, **sample}]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def push(report, continuous=False):
    endpoint = os.getenv("SENTINEL_INGEST", "")
    key = os.getenv("SENTINEL_KEY", "")
    parsed = urlsplit(endpoint)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or parsed.path != "/api/ingest"
        or not key.startswith("sai_")
        or not (
            parsed.scheme == "https"
            or (
                parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        )
    ):
        raise SystemExit(
            "Set SENTINEL_INGEST to the HTTPS /api/ingest URL and SENTINEL_KEY to the project's key."
        )
    req = Request(
        endpoint,
        data=json.dumps(report, allow_nan=False).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "X-Sentinel-Collector": "connector/2.0",
        },
    )
    if any(
        k in os.environ
        for k in ("SENTINEL_CLIENT_CERT", "SENTINEL_CLIENT_KEY", "SENTINEL_SERVER_CA")
    ):
        if __package__:
            from .sentinel_outbox import private_client
        else:
            from sentinel_outbox import private_client
        sender = private_client(endpoint, NoRedirect)
    else:
        sender = build_opener(NoRedirect)
    # Keep one immutable payload. A lost response may follow a committed write.
    delay = 2
    attempt = 0
    while True:
        attempt += 1
        wait = delay
        try:
            with sender.open(req, timeout=15) as response:
                result = json.loads(response.read(1024))
                accepted, duplicates = result["accepted"], result["duplicates"]
                if (
                    type(accepted) is not int
                    or type(duplicates) is not int
                    or min(accepted, duplicates) < 0
                    or accepted + duplicates
                    != (
                        len(report["events"])
                        if "events" in report
                        else len(report["records"])
                        if "records" in report
                        else 1
                    )
                ):
                    raise ValueError
                print(f"Saved {accepted}, already received {duplicates}", flush=True)
                return
        except HTTPError as exc:
            exc.close()
            if exc.code not in {408, 429, 500, 502, 503, 504}:
                raise SystemExit(
                    f"Delivery rejected (HTTP {exc.code}). Check the project key, source and address."
                ) from None
            hint = exc.headers.get("Retry-After", "") if exc.headers else ""
            if re.fullmatch(r"[0-9]{1,3}", hint):
                wait = max(delay, min(int(hint), 60))
        except (OSError, HTTPException):
            pass
        except (KeyError, ValueError, TypeError):
            raise SystemExit(
                "Unexpected ingest response. Verify the SentinelAI address."
            ) from None
        if continuous == "buffer":
            raise ConnectionError("Delivery deferred")
        if not continuous and attempt >= 3:
            raise SystemExit(
                "Delivery failed after three attempts. Check connectivity and retry."
            )
        print(
            f"Delivery interrupted. Retrying the same report in {wait}s.",
            file=sys.stderr,
            flush=True,
        )
        time.sleep(wait)
        delay = min(delay * 2, 60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "provider",
        choices=["github", "aws", "docker", "mysql", "pgsql", "rds", "azure"],
    )
    parser.add_argument("target")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", help="Write a new JSON report")
    output.add_argument(
        "--push", action="store_true", help="Send to a reachable SentinelAI server"
    )
    parser.add_argument(
        "--watch", action="store_true", help="Repeat with --push until interrupted"
    )
    parser.add_argument(
        "--outbox",
        help="Private SQLite file for restart recovery with --push. Requires sentinel_outbox.py.",
    )
    parser.add_argument(
        "--buffer", help="Private SQLite file for up to 1,000 offline reports"
    )
    args = parser.parse_args()
    if args.outbox and args.buffer:
        parser.error("Choose either --outbox or --buffer.")
    if (args.outbox or args.buffer) and not args.push:
        parser.error("--outbox requires --push")
    if args.watch and not args.push:
        parser.error("--watch requires --push")
    provider = args.provider
    target = args.target.lower() if provider == "github" else args.target

    def deliver(report):
        push(report, continuous="buffer" if args.buffer else args.watch)

    box = None
    if args.outbox or args.buffer:
        try:
            from sentinel_outbox import Outbox
        except ImportError:
            parser.error(
                "Save sentinel_outbox.py next to this script before using --outbox."
            )
        if args.buffer:
            if __package__:
                from .sentinel_outbox import Buffer
            else:
                from sentinel_outbox import Buffer
        box = (Buffer if args.buffer else Outbox)(
            args.outbox or args.buffer, [provider, target]
        )
        if box.resume(deliver) and not args.watch:
            return
    while True:
        try:
            if args.buffer:
                box.resume(deliver)
            if provider in {"mysql", "pgsql"}:
                samples = database(target, provider)
            elif provider == "rds":
                samples = aws(target, rds=True)
            else:
                samples = {
                    "github": github,
                    "aws": aws,
                    "docker": docker,
                    "azure": azure,
                }[provider](target)
            samples.sort(key=lambda s: s["timestamp"])
        except ProviderTimeout:
            if not args.watch:
                raise SystemExit(
                    "Provider timed out. Check connectivity and retry."
                ) from None
            print("Provider timed out. Retrying in 60s.", file=sys.stderr, flush=True)
            time.sleep(60)
            continue
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            ZeroDivisionError,
            OverflowError,
        ):
            raise SystemExit(
                "Unexpected CLI output. Check the CLI version and resource."
            ) from None
        if samples:
            report = {"provider": provider, "target": target, "records": samples}
            if args.push:
                if box:
                    box.send(report, deliver)
                else:
                    deliver(report)
            else:
                path = Path(args.out or f"sentinel-{provider}.json")
                try:
                    with path.open("x", encoding="utf-8") as dest:
                        json.dump(report, dest, allow_nan=False, indent=2)
                except FileExistsError:
                    raise SystemExit(
                        "Choose another file with --out. Existing files are never overwritten."
                    ) from None
                print(f"Saved {len(samples)} readings to {path}")
        elif not args.watch:
            raise SystemExit(
                "No qualifying readings found. Check the selected resource and recent activity."
            )
        else:
            print("No readings available yet.", flush=True)
        if not args.watch:
            if args.buffer:
                box.finish()
            return
        time.sleep(300 if provider in {"aws", "rds", "azure"} else 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
