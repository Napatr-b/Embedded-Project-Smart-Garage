"""Parking events: bay occupancy from the node's ultrasonic -> POST /api/parking -> Supabase (rubric M5, E4).

- OccupancyDetector turns distance readings into OCCUPIED / VACANT with hysteresis, so noise near the
  threshold does not flip the state back and forth.
- ParkingService queues each change in the SQLite outbox and uploads it in the background (outbox.py).

Quick connection test without the sensor node (uses gateway-pi/.env):

    python3 gateway-pi/parking.py --test occupied
"""

from __future__ import annotations

import argparse
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Optional

from cloud_api import DEFAULT_ENV, ApiConfig, clock_synced, load_env, post
from outbox import DEFAULT_DB, SENT, Outbox, SendResult, Uploader

log = logging.getLogger("parking")


@dataclass(frozen=True)
class ParkingConfig:
    node_id: int = 1  # the node whose ultrasonic watches the bay
    occupied_mm: int = 600  # car present at or below this distance...
    vacant_mm: int = 800  # ...bay empty at or above this one (the gap is the hysteresis)
    confirm: int = 3  # readings in a row needed before the state changes
    confirm_s: float = 0.0  # ...and the new reading must also have lasted this long (a hand passing is not a car)
    log_every_s: float = 2.0  # print the distance in the gateway terminal this often (0 = only changes)

    @staticmethod
    def from_env(env: Dict[str, str]) -> "ParkingConfig":
        # Distances in cm (PARKING_OCCUPIED_CM / PARKING_VACANT_CM) are easiest for a tabletop model;
        # the older _MM settings still work when the _CM ones are not set.
        def mm(cm_key: str, mm_key: str, default_mm: int) -> int:
            if env.get(cm_key, "").strip():
                return round(float(env[cm_key]) * 10)
            return int(env.get(mm_key, str(default_mm)))

        cfg = ParkingConfig(
            node_id=int(env.get("PARKING_NODE_ID", "1")),
            occupied_mm=mm("PARKING_OCCUPIED_CM", "PARKING_OCCUPIED_MM", 600),
            vacant_mm=mm("PARKING_VACANT_CM", "PARKING_VACANT_MM", 800),
            confirm=int(env.get("PARKING_CONFIRM", "3")),
            confirm_s=float(env.get("PARKING_CONFIRM_S", "0")),
            log_every_s=float(env.get("PARKING_LOG_EVERY_S", "2")),
        )
        if cfg.occupied_mm >= cfg.vacant_mm:
            raise SystemExit("PARKING_OCCUPIED_CM must be smaller than PARKING_VACANT_CM")
        if cfg.confirm < 1 or cfg.confirm_s < 0:
            raise SystemExit("PARKING_CONFIRM must be >= 1 and PARKING_CONFIRM_S >= 0")
        return cfg


class OccupancyDetector:
    """OCCUPIED after `confirm` readings <= occupied_mm in a row, VACANT after `confirm` readings >= vacant_mm.
    With confirm_s > 0 the run of readings must also span that many seconds.

    Readings between the two thresholds, and NO_ECHO (None), reset the streak and never change the state.
    """

    def __init__(self, occupied_mm: int, vacant_mm: int, confirm: int = 3, confirm_s: float = 0.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.occupied_mm = occupied_mm
        self.vacant_mm = vacant_mm
        self.confirm = confirm
        self.confirm_s = confirm_s
        self._clock = clock
        self.state: Optional[bool] = None  # None = unknown until the first confirmed state
        self.since: Optional[str] = None  # UTC time the current state was confirmed (for "parked for 2 h")
        self._candidate: Optional[bool] = None
        self._streak = 0
        self._candidate_at = 0.0

    def looks(self, distance_mm: Optional[int]) -> Optional[bool]:
        """What one reading suggests: True = car, False = empty, None = no echo or in between."""
        if distance_mm is None:
            return None
        if distance_mm <= self.occupied_mm:
            return True
        if distance_mm >= self.vacant_mm:
            return False
        return None

    def update(self, distance_mm: Optional[int]) -> Optional[bool]:
        """Feed one reading. Returns the new state (True = occupied) when it changes, else None."""
        looks = self.looks(distance_mm)
        now = self._clock()
        if looks is None or looks == self.state:
            self._candidate, self._streak = None, 0
            return None
        if looks == self._candidate:
            self._streak += 1
        else:
            self._candidate, self._streak, self._candidate_at = looks, 1, now
        if self._streak >= self.confirm and now - self._candidate_at >= self.confirm_s:
            self.state = looks
            self.since = utc_now_iso()
            self._candidate, self._streak = None, 0
            return looks
        return None

    def progress(self) -> str:
        """For the terminal: how far a pending change has got, e.g. '2/3 readings, 1.0/5 s'."""
        if self._candidate is None:
            return ""
        text = f"{self._streak}/{self.confirm} readings"
        if self.confirm_s:
            text += f", {self._clock() - self._candidate_at:.1f}/{self.confirm_s:g} s"
        return text


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def make_event(gateway_id: str, occupied: bool, occurred_at: Optional[str] = None) -> Dict[str, object]:
    # event_id is created once, so a retry of the same event is recognised by the API as a duplicate.
    return {
        "event_id": str(uuid.uuid4()),
        "gateway_id": gateway_id,
        "occupied": occupied,
        "occurred_at": occurred_at or utc_now_iso(),
    }


def send_event(api: ApiConfig, event: Dict[str, object], _blob: Optional[bytes] = None) -> SendResult:
    result, detail, _ = post(api, "/api/parking", json.dumps(event).encode(), "application/json")
    return result, detail


def describe(event: Dict[str, object]) -> str:
    return f"{'OCCUPIED' if event['occupied'] else 'VACANT'} at {event['occurred_at']}"


class ParkingService:
    """Feed it ultrasonic readings from the bay node; it queues and uploads state changes."""

    def __init__(self, api: ApiConfig, cfg: ParkingConfig, outbox: Optional[Outbox] = None,
                 send=None, on_change: Optional[Callable[[bool, Optional[int]], None]] = None) -> None:
        self.api, self.cfg, self.on_change = api, cfg, on_change
        self.detector = OccupancyDetector(cfg.occupied_mm, cfg.vacant_mm, cfg.confirm, cfg.confirm_s)
        self._last_log = -1e9
        self.outbox = outbox or Outbox("parking_outbox", DEFAULT_DB)
        self.uploader = Uploader("parking", self.outbox, send or (lambda m, b: send_event(api, m)), describe)

    def start(self) -> "ParkingService":
        self.uploader.start()
        return self

    def stop(self) -> None:
        self.uploader.stop()

    def _log_reading(self, distance_mm: Optional[int]) -> None:
        """Ultrasonic in the gateway terminal every PARKING_LOG_EVERY_S, e.g.
        'bay: 12.3 cm -> car (<= 15 cm) | state VACANT, changing: 2/3 readings'."""
        now = time.monotonic()
        if self.cfg.log_every_s <= 0 or now - self._last_log < self.cfg.log_every_s:
            return
        self._last_log = now
        d = self.detector
        looks = d.looks(distance_mm)
        reading = "no echo" if distance_mm is None else f"{distance_mm / 10:.1f} cm"
        zone = ("no echo" if distance_mm is None else
                f"car (<= {self.cfg.occupied_mm / 10:g} cm)" if looks else
                f"empty (>= {self.cfg.vacant_mm / 10:g} cm)" if looks is False else
                f"in between ({self.cfg.occupied_mm / 10:g}-{self.cfg.vacant_mm / 10:g} cm, no change)")
        state = {True: "OCCUPIED", False: "VACANT", None: "UNKNOWN"}[d.state]
        pending = d.progress()
        log.info("bay: %s -> %s | state %s%s", reading, zone, state, f", changing: {pending}" if pending else "")

    def on_distance(self, node_id: int, distance_mm: Optional[int]) -> None:
        if node_id != self.cfg.node_id:
            return  # other nodes (e.g. fake nodes 2 and 3) do not watch this bay
        change = self.detector.update(distance_mm)
        self._log_reading(distance_mm)
        if change is not None:
            log.info("bay %s (distance %s mm)", "OCCUPIED" if change else "VACANT", distance_mm)
            event = make_event(self.api.gateway_id, change)
            self.uploader.queue(str(event["event_id"]), event)
            if self.on_change:
                self.on_change(change, distance_mm)


def main() -> None:
    p = argparse.ArgumentParser(description="Send one test parking event through the API")
    p.add_argument("--test", choices=["occupied", "vacant"], required=True)
    p.add_argument("--env", type=Path, default=DEFAULT_ENV)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    api = ApiConfig.from_env(load_env(args.env))
    if not clock_synced():
        log.warning("system clock not synced yet: occurred_at may be wrong")
    event = make_event(api.gateway_id, args.test == "occupied")
    log.info("POST %s %s", api.url("/api/parking"), json.dumps(event))
    result, detail = send_event(api, event)
    log.info("result: %s, %s", result, detail)
    raise SystemExit(0 if result == SENT else 1)


if __name__ == "__main__":
    main()
