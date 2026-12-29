"""Private ASGI request instrumentation and durable SentinelAI sender. Python 3.11+."""

import argparse
import asyncio
import hashlib
import importlib
import json
import os
import re
import sqlite3
import stat
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

CAPACITY = 10000
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
PROFILE = {
    ("GET", "/auth/me", 401): "signed_out",
    ("POST", "/orders/{order_id}/pay", 402): "card_declined",
}


def database(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("Use a private queue file.")
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or (
        os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise ValueError("Require queue ownership and mode 0600.")
    db = sqlite3.connect(path, timeout=0.3)
    db.execute(
        "CREATE TABLE IF NOT EXISTS queue (id INTEGER PRIMARY KEY, event TEXT NOT NULL)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    return db


def add(db, events):
    if db.execute("SELECT count(*) FROM queue").fetchone()[0] + len(events) > CAPACITY:
        return False
    db.executemany(
        "INSERT INTO queue(event) VALUES(?)",
        [(json.dumps(e, allow_nan=False),) for e in events],
    )
    return True


def enqueue(path, event):
    with closing(database(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not add(db, [event]):
            db.execute(
                "INSERT INTO state VALUES('dropped','1') ON CONFLICT(k) DO UPDATE SET v=v+1"
            )
            return False
        return True


def state(db, key, default=None):
    row = db.execute("SELECT v FROM state WHERE k=?", (key,)).fetchone()
    return row[0] if row else default


def save(db, key, value):
    db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, value))


def bind(db, source):
    identity = hashlib.sha256(
        json.dumps(
            [source, os.environ["SENTINEL_INGEST"], os.environ["SENTINEL_KEY"]]
        ).encode()
    ).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if state(db, "binding", identity) != identity:
            raise SystemExit(
                "Queue belongs to another source, key or endpoint. Restore it or provision a new queue."
            )
        save(db, "binding", identity)


def drain(db, deliver):
    batch = db.execute("SELECT id,event FROM queue ORDER BY id LIMIT 25").fetchall()
    if not batch:
        return 0
    deliver({"events": [json.loads(item) for _, item in batch]})
    with db:
        db.executemany("DELETE FROM queue WHERE id=? AND event=?", batch)
        save(db, "last_delivery", int(time.time()))
    return len(batch)


class Monitor:
    def __init__(self, app, path, profile="generic"):
        self.app = app
        self.path = path
        self.profile = profile

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in METHODS:
            return await self.app(scope, receive, send)
        start = time.monotonic()
        status = 500
        trace = None

        async def observe(message):
            nonlocal status, trace
            if message["type"] == "http.response.start":
                status = message["status"]
                for key, value in message.get("headers", []):
                    if key.lower() == b"x-trace-id" and re.fullmatch(
                        b"[0-9a-f]{32}", value
                    ):
                        trace = value.decode("ascii")
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            # Never fall back to the requested URL, even on a 404.
            route = getattr(scope.get("route"), "path", "")
            if route not in ("/ready", "/health", "/metrics"):
                if not isinstance(route, str) or not re.fullmatch(
                    r"[a-zA-Z0-9_./:@{}-]{1,96}", route
                ):
                    route = "/unmatched"
                method = scope["method"]
                event = {
                    "kind": "request",
                    "event_id": uuid.uuid4().hex,
                    "timestamp": int(time.time()),
                    "status": status,
                    "route": route,
                    "method": method,
                    "latency_ms": round(
                        min(86400000, (time.monotonic() - start) * 1000), 2
                    ),
                }
                if trace:
                    event["trace_id"] = trace
                if self.profile == "store" and (
                    expected := PROFILE.get((method, route, status))
                ):
                    # Preserve failures for expired sessions. Never send cookie data.
                    cookie_name = os.getenv("COOKIE_NAME", "session").encode() + b"="
                    if expected != "signed_out" or not any(
                        k.lower() == b"cookie"
                        and any(
                            part.strip().startswith(cookie_name)
                            for part in val.split(b";")
                        )
                        for k, val in scope.get("headers", [])
                    ):
                        event["expected"] = expected
                try:
                    if not await asyncio.to_thread(enqueue, self.path, event):
                        print(
                            "SentinelAI queue full. Request sample dropped.",
                            file=sys.stderr,
                        )
                except (sqlite3.Error, OSError, ValueError, RuntimeError):
                    print(
                        "SentinelAI queue unavailable. Request sample dropped.",
                        file=sys.stderr,
                    )


def create_app():
    module, name = os.environ["SENTINEL_ASGI"].split(":")
    app = getattr(importlib.import_module(module), name)
    return Monitor(
        app, os.environ["SENTINEL_QUEUE"], os.getenv("SENTINEL_PROFILE", "generic")
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["requests", "store", "status"])
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    path = os.environ["SENTINEL_QUEUE"]
    if args.source == "status" and not Path(path).is_file():
        raise SystemExit("No queue found")
    db = database(path)
    if args.source == "status":
        print(
            json.dumps(
                {
                    "pending": db.execute("SELECT count(*) FROM queue").fetchone()[0],
                    **{
                        k: int(state(db, k, 0))
                        for k in (
                            "last_delivery",
                            "dropped",
                            "heartbeat",
                            "cursor",
                            "last_poll",
                        )
                    },
                }
            )
        )
        return
    if __package__:
        from .sentinel_connect import push
    else:
        from sentinel_connect import push
    secret = os.getenv("SENTINEL_KEY_FILE")
    if secret:
        os.environ["SENTINEL_KEY"] = Path(secret).read_text().strip()
    if not os.getenv("SENTINEL_KEY", "").startswith("sai_") or not os.getenv(
        "SENTINEL_INGEST"
    ):
        raise SystemExit("Set the service key and ingestion URL.")
    if args.source == "store":
        if __package__:
            from .sentinel_store import Store
        else:
            from sentinel_store import Store
        store = Store()
    bind(db, args.source if args.source != "store" else store.identity())
    delay = 1
    while True:
        try:
            with db:
                save(db, "heartbeat", int(time.time()))
            # Drain persisted records even when the source database is down.
            sent = drain(db, lambda packet: push(packet, continuous="buffer"))
            if args.source == "store" and not sent and store.poll(db):
                sent = drain(db, lambda packet: push(packet, continuous="buffer"))
            delay = 1
            if args.once:
                return
            if not sent:
                time.sleep(2)
        except (ConnectionError, sqlite3.OperationalError):
            if args.once:
                raise SystemExit(
                    "Source or delivery unavailable. Queue retained."
                ) from None
            print("Retrying source or delivery. Queue retained.", file=sys.stderr)
            time.sleep(delay)
            delay = min(delay * 2, 60)


if __name__ == "__main__":
    main()
