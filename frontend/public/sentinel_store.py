"""Staging Store audit projection. No SQL supplied by the remote service."""

import hmac
import os
import re
import time
from pathlib import Path

if __package__:
    from .sentinel_agent import add, save, state
else:
    from sentinel_agent import add, save, state

STAGES = {
    ("order_created", "success"): "order_created",
    ("order_cancelled", "success"): "cancelled",
    ("reservation_expired", "released"): "expired",
    ("order_expired", "failure"): "expired",
    ("payment", "success"): "paid",
    ("payment", "declined"): "declined",
    ("payment", "error"): "payment_error",
    ("job_receipt", "completed"): "receipt_sent",
    ("job_receipt", "requeued"): "receipt_retry",
    ("job_receipt", "failed"): "receipt_failed",
}


def alias(secret, value):
    return hmac.digest(secret, value.encode(), "sha256").hex()[:32]


def project(row, secret):
    ident, at, action, result, trace, order = row
    stage = STAGES.get((action, result))
    if not stage or not order or not re.fullmatch("[0-9]+", order):
        return None
    event = {
        "kind": "business",
        "event_id": alias(secret, "audit:" + str(ident)),
        "timestamp": int(at.timestamp()),
        "stage": stage,
        "transaction": alias(secret, "order:" + order),
    }
    if trace and re.fullmatch("[0-9a-f]{32}", trace):
        event["trace_id"] = trace
    return event


class Store:
    def __init__(self):
        import psycopg

        self.driver = psycopg
        self.secret = Path(os.environ["SENTINEL_ALIAS_FILE"]).read_bytes().strip()
        if len(self.secret) < 32:
            raise SystemExit(
                "Provide a unique random alias secret of at least 32 bytes per store."
            )
        self.dsn = Path(os.environ["SENTINEL_STORE_DSN_FILE"]).read_text().strip()
        try:
            config = psycopg.conninfo.conninfo_to_dict(self.dsn)
        except psycopg.Error:
            raise SystemExit("Invalid PostgreSQL configuration.") from None
        host = config.get("host", "")
        if (
            not host
            or "," in host
            or "hostaddr" in config
            or "service" in config
            or (
                host not in ("127.0.0.1", "::1", "localhost")
                and not host.startswith("/")
                and config.get("sslmode") != "verify-full"
            )
        ):
            raise SystemExit("Use a local socket or PostgreSQL TLS with verify-full.")
        self.source = [host, config.get("port"), config.get("dbname")]

    def identity(self):
        return ["store", self.source, alias(self.secret, "source")]

    def poll(self, db):
        # Recheck recent IDs for concurrent transactions that commit out of sequence.
        cursor = int(state(db, "cursor", 0))
        seen = {int(i) for i in state(db, "recent", "").split(",") if i}
        try:
            with self.driver.connect(
                self.dsn,
                connect_timeout=5,
                options="-c statement_timeout=5000 -c default_transaction_read_only=on",
            ) as remote:
                rows = remote.execute(
                    "SELECT id,at,action,outcome,trace_id,order_ref FROM public.sentinel_store_events WHERE id>%s ORDER BY id LIMIT 600",
                    (max(0, cursor - 500),),
                ).fetchall()
        except self.driver.Error:
            raise ConnectionError("Store view unavailable") from None
        events = []
        for row in rows:
            if row[0] not in seen:
                event = project(row, self.secret)
                if event:
                    events.append(event)
                seen.add(row[0])
                cursor = max(cursor, row[0])
        with db:
            db.execute("BEGIN IMMEDIATE")
            if events and not add(db, events):
                raise ConnectionError("Drain the queue")
            save(db, "cursor", cursor)
            save(
                db, "recent", ",".join(str(i) for i in sorted(seen) if i > cursor - 500)
            )
            save(db, "last_poll", int(time.time()))
        return len(events)
