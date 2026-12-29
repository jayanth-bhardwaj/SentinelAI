"""Record private readiness and agent queue evidence over a real 24–72 hour window."""

import argparse
import hashlib
import itertools
import json
import os
import sqlite3
import time
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(target):
    try:
        with build_opener(NoRedirect).open(target, timeout=6) as r:
            return r.status == 200
    except (OSError, ValueError, HTTPException):
        return False


def measure(path, now, poll):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2) as db:
        state = dict(
            db.execute(
                "SELECT k,v FROM state WHERE k IN ('last_poll','heartbeat','last_delivery','dropped')"
            )
        )
        depth = db.execute("SELECT count(*) FROM queue").fetchone()[0]

    def fresh(key):
        return -10 <= now - int(state.get(key, 0)) <= 120

    return {
        "depth": depth,
        "dropped": int(state.get("dropped", 0)),
        "delivered": int(state.get("last_delivery", 0)),
        "healthy": fresh("heartbeat") and (not poll or fresh("last_poll")),
    }


def summary(rows, hours):
    first, last = rows[0], rows[-1]
    elapsed = last["at"] - first["at"]
    gap = max((b["at"] - a["at"] for a, b in itertools.pairwise(rows)), default=0)
    failures = sum(not row["ok"] for row in rows)
    traffic = all(
        any(r.get(k, {}).get("delivered", 0) >= first["at"] for r in rows)
        for k in ("requests", "store")
    )
    drained = all(last.get(k, {}).get("depth") == 0 for k in ("requests", "store"))
    complete = elapsed >= hours * 3600
    return {
        "samples": len(rows),
        "elapsed_seconds": elapsed,
        "max_gap_seconds": gap,
        "failures": failures,
        "both_senders_active": traffic,
        "drained": drained,
        "complete": complete,
        "passed": complete and not failures and 0 < gap <= 120 and drained and traffic,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hours", type=int, choices=range(24, 73), default=24, metavar="24-72"
    )
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    targets = [os.environ[k] for k in ("SENTINEL_READY", "STORE_READY")]
    for target in targets:
        url = urlsplit(target)
        if (
            not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or not (
                url.scheme == "https"
                or (
                    url.scheme == "http"
                    and url.hostname in {"localhost", "127.0.0.1", "::1"}
                )
            )
        ):
            parser.error(
                "Use HTTPS or loopback readiness URLs without credentials or parameters."
            )
    queues = {
        key: Path(os.environ[key.upper() + "_QUEUE"]).resolve()
        for key in ("requests", "store")
    }
    if len(set(queues.values())) != 2:
        parser.error("Choose distinct request and store queues.")
    binding = hashlib.sha256(repr((targets, queues, args.hours)).encode()).hexdigest()
    rows = []
    if args.state.exists():
        rows = [json.loads(line) for line in args.state.read_text().splitlines()]
        if any(row["binding"] != binding for row in rows):
            parser.error("Use a separate state file for a new configuration.")
    while True:
        if rows and rows[-1]["at"] - rows[0]["at"] >= args.hours * 3600:
            break
        now = int(time.time())
        if rows and now < rows[-1]["at"]:
            raise SystemExit("Clock moved backwards.")
        record = {
            "at": now,
            "binding": binding,
            "receiver": probe(targets[0]),
            "api": probe(targets[1]),
        }
        healthy = record["receiver"] and record["api"]
        for name, path in queues.items():
            try:
                item = record[name] = measure(path, now, name == "store")
                healthy = healthy and item["healthy"] and not item["dropped"]
            except (sqlite3.Error, OSError, ValueError):
                healthy = False
        record["ok"] = healthy
        with args.state.open("a") as out:
            print(json.dumps(record), file=out, flush=True)
            os.fsync(out.fileno())
        rows.append(record)
        if args.once or now - rows[0]["at"] >= args.hours * 3600:
            break
        time.sleep(max(1, now + 60 - time.time()))
    result = summary(rows, args.hours)
    print(json.dumps(result))
    if not (
        result["passed"] or (args.once and not result["complete"] and rows[-1]["ok"])
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
