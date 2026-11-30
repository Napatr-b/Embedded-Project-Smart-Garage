"""Store-and-forward for everything the gateway sends to the cloud (rubric E4).

Every item (a parking event, a face snapshot) is written to SQLite *before* any network call. A background
Uploader sends the queue oldest first and retries with backoff, so nothing is lost while the hotspot or the
cloud is down, and items left over from a crash or power cut are sent after the next start.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE / "data" / "outbox.db"

# What a send function returns
SENT, DROP, RETRY = "sent", "drop", "retry"
SendResult = Tuple[str, str]  # (SENT | DROP | RETRY, detail for the log)

Item = Tuple[str, Dict[str, object], Optional[bytes]]  # (item_id, metadata, optional binary payload)


class Outbox:
    """One SQLite table per kind of item. WAL mode keeps the file consistent if the Pi loses power."""

    def __init__(self, table: str, path: Path = DEFAULT_DB) -> None:
        if not table.isidentifier():
            raise ValueError("table must be a plain identifier")
        self.table = table
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            f"CREATE TABLE IF NOT EXISTS {table} ("
            " item_id TEXT PRIMARY KEY, meta TEXT NOT NULL, blob BLOB, created_at REAL NOT NULL,"
            " attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT)"
        )
        self.db.commit()

    def add(self, item_id: str, meta: Dict[str, object], blob: Optional[bytes] = None) -> None:
        with self._lock:
            self.db.execute(
                f"INSERT OR IGNORE INTO {self.table} (item_id, meta, blob, created_at) VALUES (?, ?, ?, ?)",
                (item_id, json.dumps(meta), blob, time.time()),
            )
            self.db.commit()

    def oldest(self) -> Optional[Item]:
        with self._lock:
            row = self.db.execute(
                f"SELECT item_id, meta, blob FROM {self.table} ORDER BY created_at LIMIT 1"
            ).fetchone()
        return (row[0], json.loads(row[1]), row[2]) if row else None

    def remove(self, item_id: str) -> None:
        with self._lock:
            self.db.execute(f"DELETE FROM {self.table} WHERE item_id = ?", (item_id,))
            self.db.commit()

    def mark_failed(self, item_id: str, error: str) -> None:
        with self._lock:
            self.db.execute(
                f"UPDATE {self.table} SET attempts = attempts + 1, last_error = ? WHERE item_id = ?",
                (error, item_id),
            )
            self.db.commit()

    def count(self) -> int:
        with self._lock:
            return self.db.execute(f"SELECT COUNT(*) FROM {self.table}").fetchone()[0]


class Uploader:
    """Background thread: sends one outbox oldest first. Backoff 2 s doubling to 60 s while failing.

    `send(meta, blob)` does the network call and returns (SENT | DROP | RETRY, detail):
    SENT and DROP remove the item (DROP = the server can never accept it), RETRY keeps it.
    """

    def __init__(
        self,
        name: str,
        outbox: Outbox,
        send: Callable[[Dict[str, object], Optional[bytes]], SendResult],
        describe: Callable[[Dict[str, object]], str] = lambda meta: "item",
    ) -> None:
        self.name, self.outbox, self.send, self.describe = name, outbox, send, describe
        self.log = logging.getLogger(name)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=f"{name}-upload", daemon=True)

    def start(self) -> "Uploader":
        queued = self.outbox.count()
        if queued:
            self.log.info("%d item(s) left from the last run, sending them first", queued)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=5)

    def queue(self, item_id: str, meta: Dict[str, object], blob: Optional[bytes] = None) -> None:
        self.outbox.add(item_id, meta, blob)  # saved before any network call
        self._wake.set()

    def flush_once(self) -> bool:
        """Tries the oldest queued item. Returns True if the queue moved (sent or dropped)."""
        item = self.outbox.oldest()
        if item is None:
            return False
        item_id, meta, blob = item
        result, detail = self.send(meta, blob)
        what = self.describe(meta)
        if result == SENT:
            self.outbox.remove(item_id)
            self.log.info("uploaded %s (%s), %d still queued", what, detail, self.outbox.count())
            return True
        if result == DROP:
            self.outbox.remove(item_id)
            self.log.error("server rejected %s %s, dropped: %s", what, item_id, detail)
            return True
        self.outbox.mark_failed(item_id, detail)
        self.log.warning("upload of %s failed, will retry (%d queued): %s", what, self.outbox.count(), detail)
        return False

    def _loop(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            if self.flush_once():
                backoff = 2.0
                continue  # more may be waiting: send them right away
            if self.outbox.count():
                self._wake.wait(backoff)
                backoff = min(backoff * 2, 60.0)
            else:
                self._wake.wait(30.0)
            self._wake.clear()
