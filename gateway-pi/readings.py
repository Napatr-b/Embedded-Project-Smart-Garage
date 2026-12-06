"""Environment readings -> cloud storage (rubric M5), through the same store-and-forward outbox (E4).

The node sends DHT / LDR readings every 5 s. Storing every one would be ~17 000 rows a day, so the gateway
averages them over READINGS_EVERY_S (default 120 s) and queues one row per window for POST /api/readings,
which writes the Supabase table `sensor_readings`. The dashboard's 24-hour chart reads them back
(GET /api/readings). While the Internet is down the rows wait in SQLite and go up in order later.

Run alone to send one test row: python3 gateway-pi/readings.py --test
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
import uuid
from typing import Callable, Dict, List, Optional

from cloud_api import ApiConfig, load_env, post
from outbox import DEFAULT_DB, SendResult, Outbox, Uploader
from parking import utc_now_iso

log = logging.getLogger("readings")


def send_reading(api: ApiConfig, row: Dict[str, object], _blob: Optional[bytes] = None) -> SendResult:
    result, detail, _ = post(api, "/api/readings", json.dumps(row).encode(), "application/json")
    return result, detail


def describe(row: Dict[str, object]) -> str:
    return f"reading {row.get('temperature_c')} °C {row.get('humidity_pct')} % light {row.get('light_raw')}"


def _mean(values: List[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


class ReadingsRecorder:
    """Feed it the node's readings; every `every_s` it queues the window's averages as one row."""

    def __init__(self, api: ApiConfig, node_id: int = 1, every_s: float = 120.0,
                 outbox: Optional[Outbox] = None, send=None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.node_id, self.every_s, self._clock = node_id, every_s, clock
        # One id per gateway run: (node, boot id, window number) is unique, as the table requires.
        self.boot_id = "gw-" + uuid.uuid4().hex[:12]
        self.window_no = 0
        self.outbox = outbox or Outbox("readings_outbox", DEFAULT_DB)
        self.uploader = Uploader("readings", self.outbox, send or (lambda m, b: send_reading(api, m)), describe)
        self._lock = threading.Lock()
        self._reset(clock())

    def _reset(self, now: float) -> None:
        self._started = now
        self._temp: List[float] = []
        self._hum: List[float] = []
        self._light: List[float] = []

    def start(self) -> "ReadingsRecorder":
        self.uploader.start()
        return self

    def stop(self) -> None:
        self.flush()  # keep the partial window
        self.uploader.stop()

    def add(self, node_id: int, temperature_c: Optional[float], humidity_pct: Optional[float],
            light_raw: Optional[int]) -> Optional[Dict[str, object]]:
        """One node reading. Returns the row when this reading closed a window (for tests and logs)."""
        if node_id != self.node_id:
            return None
        with self._lock:
            # A DHT that failed sends 0 / 0: skip those instead of averaging zeros into the day.
            if temperature_c is not None and humidity_pct is not None and not (temperature_c == 0 and humidity_pct == 0):
                self._temp.append(temperature_c)
                self._hum.append(humidity_pct)
            if light_raw is not None:
                self._light.append(light_raw)
            if self._clock() - self._started < self.every_s:
                return None
        return self.flush()

    def flush(self) -> Optional[Dict[str, object]]:
        with self._lock:
            now = self._clock()
            if not (self._temp or self._light):
                self._reset(now)
                return None
            t, h, l = _mean(self._temp), _mean(self._hum), _mean(self._light)
            self.window_no += 1
            row = {
                "reading_id": str(uuid.uuid4()),
                "node_id": f"node-{self.node_id}",
                "node_boot_id": self.boot_id,
                "seq_no": self.window_no,
                "sampled_at": utc_now_iso(),
                "temperature_c": None if t is None else round(t, 2),
                "humidity_pct": None if h is None else round(h, 2),
                "light_raw": None if l is None else round(l),
            }
            self._reset(now)
        self.uploader.queue(str(row["reading_id"]), row)
        return row


def main() -> None:
    p = argparse.ArgumentParser(description="Send one test environment reading through the API")
    p.add_argument("--test", action="store_true", help="queue and upload one fake reading, then exit")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    if not args.test:
        p.print_help()
        return
    api = ApiConfig.from_env(load_env())
    rec = ReadingsRecorder(api, every_s=0)
    print(rec.add(1, 25.0, 60.0, 2000))
    rec.uploader.flush_once()


if __name__ == "__main__":
    main()
