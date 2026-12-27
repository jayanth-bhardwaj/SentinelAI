"""Optional one-report disk queue for the standalone SentinelAI collectors."""

import hashlib
import json
import os
import sqlite3
import stat
from pathlib import Path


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
