"""Sample a host or an HTTP health endpoint you own. File output is the default."""

import argparse
import csv
import json
import os
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


client = build_opener(NoRedirect)


def validate(url):
    parsed = urlsplit(url)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Use a URL without credentials, query or fragment.")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Use HTTPS or a loopback HTTP endpoint.")


def check(url):
    start = time.monotonic()
    try:
        with client.open(url, timeout=8) as result:
            status = result.status
    except HTTPError as exc:
        status = exc.code
        exc.close()
    except (OSError, URLError):
        return {"level": "error"}
    return {"status": status, "latency_ms": round((time.monotonic() - start) * 1000, 2)}


def send(endpoint, key, data):
    body = json.dumps({"event_id": uuid.uuid4().hex, **data}).encode()
    req = Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        with client.open(req, timeout=10) as response:
            if json.loads(response.read(1024)).get("accepted") != 1:
                raise ValueError
    except (OSError, ValueError, URLError, AttributeError):
        raise SystemExit(
            "Delivery failed. Check the ingest address, access key and network. No redirects followed."
        ) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["http", "host"])
    parser.add_argument(
        "--push",
        action="store_true",
        help="Send to SENTINEL_INGEST using SENTINEL_KEY instead of writing a file.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=1,
        help="Number of samples. Use 0 for continuous push.",
    )
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--out", default="readings.csv")
    args = parser.parse_args()
    if (
        args.interval < 10
        or args.count < 0
        or (not args.push and not 1 <= args.count <= 1000)
    ):
        parser.error(
            "Use an interval of at least 10 seconds and 1–1000 samples for CSV."
        )
    if args.mode == "http":
        target = os.getenv("SENTINEL_TARGET", "")
        validate(target)
    else:
        try:
            import psutil
        except ImportError:
            parser.error(
                "For host checks, install psutil with python -m pip install psutil."
            )
    if args.push:
        endpoint = os.getenv("SENTINEL_INGEST", "")
        validate(endpoint)
        key = os.getenv("SENTINEL_KEY", "")
        if not key.startswith("sai_"):
            parser.error("Set SENTINEL_KEY to a project ingest key.")
    else:
        output = Path(args.out)
        with output.open("x", encoding="utf-8", newline="") as file:
            fields = [
                "timestamp",
                "status",
                "latency_ms",
                "level",
                "cpu_pct",
                "memory_pct",
            ]
            csv.writer(file).writerow(fields)
    index = 0
    while args.count == 0 or index < args.count:
        sample = (
            check(target)
            if args.mode == "http"
            else {
                "cpu_pct": psutil.cpu_percent(interval=1),
                "memory_pct": psutil.virtual_memory().percent,
            }
        )
        sample["timestamp"] = int(time.time())
        if args.push:
            send(endpoint, key, sample)
        else:
            with output.open("a", encoding="utf-8", newline="") as file:
                csv.DictWriter(file, fieldnames=fields).writerow(sample)
        index += 1
        print("Sent" if args.push else "Recorded", index, flush=True)
        if args.count == 0 or index < args.count:
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
