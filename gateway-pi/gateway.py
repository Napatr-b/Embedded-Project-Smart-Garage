"""Smart Garage gateway app on the Raspberry Pi.

Wires the parts together, each on its own thread:
- node link (UDP from the sensor nodes) -> parking events -> /api/parking -> Supabase
- webcam -> Face Recognition -> one snapshot per visit -> /api/snapshot -> Supabase Storage
The door controller and MQTT will be added here as they are ported.

    python3 gateway-pi/gateway.py              # everything
    python3 gateway-pi/gateway.py --no-camera  # node link + parking only

Settings come from gateway-pi/.env (copy .env.example; never commit .env).
"""

from __future__ import annotations

import argparse
import logging
import time

import garage_protocol as gp
from cloud_api import DEFAULT_ENV, ApiConfig, clock_synced, load_env
from node_link import NodeLinkServer
from parking import ParkingConfig, ParkingService

log = logging.getLogger("gateway")


def wait_for_clock(max_wait_s: float = 60.0) -> None:
    """Event timestamps must be real UTC. After an offline boot the Pi's clock is wrong until NTP syncs."""
    start = time.monotonic()
    while not clock_synced() and time.monotonic() - start < max_wait_s:
        time.sleep(1)
    if not clock_synced():
        log.warning("clock still not synced after %.0f s: event times may be wrong", max_wait_s)


def main() -> None:
    p = argparse.ArgumentParser(description="Smart Garage gateway (Raspberry Pi)")
    p.add_argument("--no-camera", action="store_true", help="run without the webcam / Face Recognition")
    p.add_argument("--beacon-to", default="255.255.255.255", help="see node_link.py --help; 'off' disables it")
    p.add_argument("--stats-every", type=float, default=30.0, help="seconds between stats lines")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    env = load_env(DEFAULT_ENV)
    api = ApiConfig.from_env(env)
    wait_for_clock()
    stoppers = []

    pcfg = ParkingConfig.from_env(env)
    parking = ParkingService(api, pcfg).start()
    stoppers.append(parking.stop)
    log.info("parking: node %d, occupied <= %d mm, vacant >= %d mm, %d readings to confirm",
             pcfg.node_id, pcfg.occupied_mm, pcfg.vacant_mm, pcfg.confirm)

    def on_message(node_id: int, seq: int, decoded: object, addr) -> None:
        # Runs on the node-rx thread: keep it quick. Uploads happen on the uploader threads.
        if isinstance(decoded, gp.Ultrasonic):
            parking.on_distance(node_id, decoded.distance_mm)

    beacon_to = None if args.beacon_to == "off" else (args.beacon_to, gp.UDP_NODE_PORT)
    link = NodeLinkServer(on_message=on_message, beacon_to=beacon_to).start()
    stoppers.insert(0, link.stop)

    vision = None
    if not args.no_camera:
        # Imported here so the gateway still runs on a machine without OpenCV when --no-camera is used.
        from snapshots import RECOGNIZED, UNKNOWN, SnapshotService, encode_snapshot
        from vision import Vision, VisionConfig

        snapshots = SnapshotService(api).start()
        stoppers.append(snapshots.stop)

        def on_decision(decision, frame, boxes) -> None:
            kind, name, score = decision
            label = name if kind == "RECOGNIZED" else "UNKNOWN"
            log.info("face at the entrance: %s (score %.3f)", label, score)
            # Door control goes here later: open for RECOGNIZED, alert for UNKNOWN (M4 closed loop).
            snapshots.submit(RECOGNIZED if kind == "RECOGNIZED" else UNKNOWN, name, score,
                             encode_snapshot(frame, boxes, label))

        vision = Vision(VisionConfig.from_env(env), on_decision).start()
        stoppers.insert(0, vision.stop)

    try:
        last_frames, last_t = 0, time.monotonic()
        while True:
            time.sleep(args.stats_every)
            link.log_stats()
            if vision:
                now = time.monotonic()
                log.info("vision: %.1f FPS", (vision.frames - last_frames) / (now - last_t))
                last_frames, last_t = vision.frames, now
    except KeyboardInterrupt:
        pass
    finally:
        for stop in stoppers:
            stop()


if __name__ == "__main__":
    main()
