"""Read one authorized source using its local CLI. Default output is a private JSON report."""

import argparse
import json
import math
import os
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


def run(*command):
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "AWS_PAGER": ""}
    env.pop("SENTINEL_KEY", None)
    env.pop("SENTINEL_INGEST", None)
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


def aws(target):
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
            "AWS/EC2",
            "--metric-name",
            "CPUUtilization",
            "--dimensions",
            "Name=InstanceId,Value=" + instance,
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


def push(report):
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
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        with build_opener(NoRedirect).open(req, timeout=15) as response:
            result = json.loads(response.read(1024))
            print(
                f"Saved {int(result['accepted'])}, already received {int(result['duplicates'])}",
                flush=True,
            )
    except (OSError, KeyError, ValueError, TypeError):
        raise SystemExit(
            "Delivery failed. Check the project type, source, key and reachable ingest URL."
        ) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["github", "aws", "docker"])
    parser.add_argument("target")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", help="Write a new JSON report")
    output.add_argument(
        "--push", action="store_true", help="Send to a reachable SentinelAI server"
    )
    parser.add_argument(
        "--watch", action="store_true", help="Repeat with --push until interrupted"
    )
    args = parser.parse_args()
    if args.watch and not args.push:
        parser.error("--watch requires --push")
    provider = args.provider
    target = args.target.lower() if provider == "github" else args.target
    while True:
        try:
            samples = {"github": github, "aws": aws, "docker": docker}[provider](target)
            samples.sort(key=lambda s: s["timestamp"])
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
                push(report)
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
            return
        time.sleep(300 if provider == "aws" else 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
