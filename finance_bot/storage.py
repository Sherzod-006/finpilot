"""Small persistent state for Telegram delivery and uncertain API writes."""

import fcntl
import json
import sqlite3
from pathlib import Path


class State:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = path.with_suffix(".lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            raise RuntimeError("Bu papkada botning boshqa nusxasi ishlayapti.") from None
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        with self.db:
            self.db.execute("REPLACE INTO state VALUES (?, ?)", (key, json.dumps(value)))

    def delete(self, key):
        with self.db:
            self.db.execute("DELETE FROM state WHERE key = ?", (key,))

    def finish_save(self, key, lock):
        deletions = [f"create:{key}"]
        if lock:
            deletions.append(lock)
        with self.db:
            self.db.execute("REPLACE INTO state VALUES (?, ?)", (f"draft:{key}", '{"status":"saved"}'))
            self.db.executemany("DELETE FROM state WHERE key = ?", ((item,) for item in deletions))

    def close(self):
        self.db.close()
        self.lock.close()
