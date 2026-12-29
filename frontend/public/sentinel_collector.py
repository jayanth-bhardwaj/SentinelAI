"""Sample a host or an HTTP health endpoint you own. File output is the default."""

import argparse
import csv
import json
import os
import socket
import sys
import time
import uuid
from http.client import HTTPException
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
    except (OSError, URLError, HTTPException):
        return {"level": "error"}
    return {"status": status, "latency_ms": round((time.monotonic() - start) * 1000, 2)}


def network(psutil):
    try:
        return psutil.net_io_counters(nowrap=False)
    except (OSError, NotImplementedError, RuntimeError):
        return None


def host_sample(psutil, volume):
    """One-second host snapshot. Only aggregate values leave the host."""
    before = network(psutil)
    started = time.monotonic()
    cpu = psutil.cpu_percent(interval=1)
    after = network(psutil)
    elapsed = time.monotonic() - started
    sample = {
        "cpu_pct": cpu,
        "memory_pct": psutil.virtual_memory().percent,
        "disk_pct": psutil.disk_usage(volume).percent,
    }
    # A reset, unavailable counter or invalid time is missing data, never zero traffic.
    if before and after and elapsed > 0:
        for name, counter in (
            ("net_rx_bytes_s", "bytes_recv"),
            ("net_tx_bytes_s", "bytes_sent"),
        ):
            delta = getattr(after, counter) - getattr(before, counter)
            if delta >= 0:
                sample[name] = round(delta / elapsed, 2)
    return sample


def send(endpoint, key, data, continuous=False):
    # An interrupted response may already have committed. Reuse this event ID.
    body = json.dumps({"event_id": uuid.uuid4().hex, **data}).encode()
    req = Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "X-Sentinel-Collector": "agent/2.0",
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
        sender = client
    delay = 2
    attempt = 0
    while True:
        try:
            with sender.open(req, timeout=10) as response:
                result = json.loads(response.read(1024))
                if isinstance(result, dict) and (
                    result.get("accepted") == 1 or result.get("duplicates") == 1
                ):
                    return
                raise ValueError
        except HTTPError as exc:
            status = exc.code
            exc.close()
            if status not in {408, 429, 500, 502, 503, 504}:
                raise SystemExit(
                    f"Delivery rejected (HTTP {status}). Check the URL, project key and payload."
                ) from None
        except (OSError, URLError, HTTPException):
            pass
        except ValueError:
            raise SystemExit(
                "Unexpected ingest response. Verify the SentinelAI address."
            ) from None
        attempt += 1
        if continuous == "buffer":
            raise ConnectionError("Delivery deferred")
        if not continuous and attempt >= 3:
            raise SystemExit(
                "Delivery failed after three attempts. Check the network and endpoint."
            )
        print(
            f"Delivery interrupted. Retrying the same reading in {delay}s.",
            file=sys.stderr,
            flush=True,
        )
        time.sleep(delay)
        delay = min(60, 2 * delay)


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
    parser.add_argument(
        "--volume",
        default=Path.cwd().anchor,
        help="Host volume to measure. Defaults to the filesystem root or current drive.",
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
        if not Path(args.volume).is_dir():
            parser.error("Choose an accessible directory on the monitored volume.")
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
                "disk_pct",
                "net_rx_bytes_s",
                "net_tx_bytes_s",
            ]
            csv.writer(file).writerow(fields)

    def deliver(sample):
        send(
            endpoint,
            key,
            sample,
            continuous="buffer" if args.buffer else args.count == 0,
        )

    index = 0
    box = None
    if args.outbox or args.buffer:
        try:
            from sentinel_outbox import Outbox
        except ImportError:
            parser.error(
                "Save sentinel_outbox.py next to this script before using --outbox."
            )
        source = (
            target
            if args.mode == "http"
            else [socket.gethostname(), os.path.abspath(args.volume)]
        )
        if args.buffer:
            if __package__:
                from .sentinel_outbox import Buffer
            else:
                from sentinel_outbox import Buffer
        box = (Buffer if args.buffer else Outbox)(
            args.outbox or args.buffer, [args.mode, source]
        )
        if box.resume(deliver):
            index = 1
            print("Recovered pending reading", flush=True)
    while args.count == 0 or index < args.count:
        started = time.monotonic()
        sample = (
            check(target) if args.mode == "http" else host_sample(psutil, args.volume)
        )
        sample["timestamp"] = int(time.time())
        if args.push:
            if box:
                box.send({"event_id": uuid.uuid4().hex, **sample}, deliver)
            else:
                deliver(sample)
        else:
            with output.open("a", encoding="utf-8", newline="") as file:
                csv.DictWriter(file, fieldnames=fields).writerow(sample)
        index += 1
        print(
            "Processed" if args.buffer else "Sent" if args.push else "Recorded",
            index,
            flush=True,
        )
        if args.count == 0 or index < args.count:
            time.sleep(max(0, args.interval - (time.monotonic() - started)))
    if args.buffer:
        box.finish()


if __name__ == "__main__":
    main()
