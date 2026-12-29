"""Optional one-report disk queue for the standalone SentinelAI collectors."""

import hashlib
import json
import os
import sqlite3
import ssl
import stat
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, build_opener


def private_client(endpoint, redirect):
    # Only used for ingest. Never present our client identity to monitored websites.
    if urlsplit(endpoint).scheme != "https":
        raise SystemExit("Collector certificates require an HTTPS ingest endpoint.")
    try:
        cert = os.environ["SENTINEL_CLIENT_CERT"]
        key = Path(os.environ["SENTINEL_CLIENT_KEY"])
        ca = os.environ["SENTINEL_SERVER_CA"]
        info = key.stat()
        if not cert or not ca or key.is_symlink() or not stat.S_ISREG(info.st_mode):
            raise ValueError
        if os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError
        context = ssl.create_default_context(cafile=ca)
        context.load_cert_chain(cert, key, password=lambda: "")
        return build_opener(redirect, HTTPSHandler(context=context))
    except (KeyError, OSError, ValueError):
        raise SystemExit(
            "Check collector certificate, private key permissions and server CA."
        ) from None


class Outbox:
    """Commit before sending. Acknowledge only the exact payload that was sent."""

    def __init__(self, path, source):
        endpoint = os.getenv("SENTINEL_INGEST", "")
        key = os.getenv("SENTINEL_KEY", "")
        if not endpoint or not key.startswith("sai_"):
            raise SystemExit(
                "Set SENTINEL_INGEST and SENTINEL_KEY before using the outbox."
            )
        self.binding = hashlib.sha256(
            json.dumps([endpoint, key, source]).encode()
        ).hexdigest()
        file = Path(path)
        if file.is_symlink():
            raise SystemExit("Choose a private outbox file, not a link.")
        file.touch(mode=0o600, exist_ok=True)
        info = file.stat()
        if not stat.S_ISREG(info.st_mode) or (
            os.name == "posix" and (info.st_mode & 0o077 or info.st_uid != os.getuid())
        ):
            raise SystemExit(
                "Use a private outbox file owned by the collector with mode 0600."
            )
        self.db = sqlite3.connect(file)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY CHECK(id=1), binding TEXT NOT NULL, payload TEXT NOT NULL)"
        )

    def resume(self, deliver):
        row = self.db.execute(
            "SELECT binding,payload FROM pending WHERE id=1"
        ).fetchone()
        if row is None:
            return False
        if row[0] != self.binding:
            raise SystemExit(
                "Pending report belongs to a different source, endpoint or key. Use its original settings or another outbox."
            )
        deliver(json.loads(row[1]))
        with self.db:
            self.db.execute(
                "DELETE FROM pending WHERE id=1 AND binding=? AND payload=?", row
            )
        return True

    def send(self, payload, deliver):
        data = json.dumps(payload, allow_nan=False)
        with self.db:
            self.db.execute("INSERT INTO pending VALUES(1,?,?)", (self.binding, data))
        self.resume(deliver)


class Buffer(Outbox):
    """Bounded FIFO. Only transient transport failures may defer delivery."""

    capacity = 1000

    def __init__(self, path, source):
        super().__init__(path, source)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS backlog (id INTEGER PRIMARY KEY AUTOINCREMENT, binding TEXT NOT NULL, payload TEXT NOT NULL)"
        )
        if self.db.execute("SELECT 1 FROM pending").fetchone():
            raise SystemExit(
                "Recover the old --outbox first or choose another buffer file."
            )
        self.retry_at = 0
        self.delay = 2
        self.check_binding()

    def check_binding(self):
        if self.db.execute(
            "SELECT 1 FROM backlog WHERE binding != ? LIMIT 1", (self.binding,)
        ).fetchone():
            raise SystemExit(
                "Restore the original source, key and endpoint to replay this buffer."
            )

    def resume(self, deliver):
        import sys
        import time

        while time.monotonic() >= self.retry_at:
            row = self.db.execute(
                "SELECT id,binding,payload FROM backlog ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                break
            ident, binding, payload = row
            if binding != self.binding:
                raise SystemExit("Buffer belongs to another collector.")
            try:
                deliver(json.loads(payload))
            except ConnectionError:
                self.retry_at = time.monotonic() + self.delay
                self.delay = min(self.delay * 2, 60)
                print(
                    "Delivery offline. Reports remain on disk for replay.",
                    file=sys.stderr,
                )
                break
            self.delay = 2
            with self.db:
                self.db.execute(
                    "DELETE FROM backlog WHERE id=? AND binding=?", (ident, binding)
                )
        # Resuming a stream does not replace today's sample.
        return False

    def send(self, payload, deliver):
        data = json.dumps(payload, allow_nan=False)
        if len(data.encode()) > 16384:
            raise SystemExit("Report exceeds 16 KiB. Split the batch before replay.")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.check_binding()
            if (
                self.db.execute("SELECT COUNT(*) FROM backlog").fetchone()[0]
                >= self.capacity
            ):
                raise SystemExit(
                    "Buffer full. New sample not stored. Replay before continuing."
                )
            self.db.execute(
                "INSERT INTO backlog(binding,payload) VALUES(?,?)", (self.binding, data)
            )
        self.resume(deliver)

    def finish(self):
        if self.db.execute("SELECT 1 FROM backlog LIMIT 1").fetchone():
            raise SystemExit(
                "Unsent reports remain in the buffer. Restart with the same settings to replay."
            )
