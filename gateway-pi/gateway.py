"""Smart Garage gateway app on the Raspberry Pi.

Wires the parts together, each on its own thread:
- node link (UDP from the sensor nodes) -> parking events -> /api/parking -> Supabase
- webcam -> Face Recognition -> one snapshot per visit -> /api/snapshot -> Supabase Storage
- MQTT over TLS (if MQTT_HOST is set): live telemetry/status/events to the dashboard, commands back
- door: servo + hall sensor (door.py). An enrolled face opens it; Open/Close/Stop from the dashboard

    python3 gateway-pi/gateway.py              # everything
    python3 gateway-pi/gateway.py --no-camera  # without the webcam / Face Recognition

Settings come from gateway-pi/.env (copy .env.example; never commit .env).
"""

from __future__ import annotations

import argparse
import logging
import time
import uuid
from typing import Optional

import garage_protocol as gp
from cloud_api import DEFAULT_ENV, ApiConfig, clock_synced, load_env
from door import CLOSED, DoorConfig, DoorService
from mqtt_link import MqttConfig, MqttLink, Telemetry
from node_link import NodeLinkServer
from parking import ParkingConfig, ParkingService
from readings import ReadingsRecorder

log = logging.getLogger("gateway")


def wait_for_clock(max_wait_s: float = 60.0) -> bool:
    """Event timestamps must be real UTC. After an offline boot the Pi's clock is wrong until NTP syncs."""
    start = time.monotonic()
    while not clock_synced() and time.monotonic() - start < max_wait_s:
        time.sleep(1)
    if not clock_synced():
        log.warning("clock still not synced after %.0f s: event times may be wrong", max_wait_s)
        return False
    return True


def node_telemetry(decoded: object) -> dict:
    """Node frame -> telemetry fields (docs/integration-contract.md). ENS160 zeros mean 'no reading yet'."""
    if isinstance(decoded, gp.Ultrasonic):
        return {"distanceCm": decoded.distance_cm}
    if isinstance(decoded, gp.Readings):
        r = decoded
        ens_ok = 1 <= r.aqi <= 5
        return {
            "temperature": round(r.temperature_c, 2),
            "humidity": round(r.humidity_pct, 2),
            "ldrRaw": r.ldr_raw,
            "ledOn": r.led_on,
            "aqi": r.aqi if ens_ok else None,
            "tvocPpb": r.tvoc_ppb if ens_ok else None,
            "eco2Ppm": r.eco2_ppm if ens_ok else None,
        }
    return {}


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
    synced = wait_for_clock()
    stoppers = []

    telemetry = Telemetry()
    mqtt: Optional[MqttLink] = None
    vision = None

    # Door first (it is started later, once the camera can watch the doorway).
    dcfg = DoorConfig.from_env(env)

    # Camera doorway check (DOOR_INTERLOCK), off by default: the camera faces the approach, not the swing of
    # the flap, so a person in view is no reason to stop the door. "faces" / "motion" turn the old check back
    # on (a face, or any movement, in view holds back and reverses automatic closing).
    interlock = env.get("DOOR_INTERLOCK", "off").strip().lower()
    if interlock not in ("faces", "motion", "off"):
        raise SystemExit("DOOR_INTERLOCK must be off, faces or motion")
    if interlock != "off":
        log.info("DOOR_INTERLOCK=%s: automatic closing waits while the camera sees someone", interlock)

    def doorway_blocked(door_moving: bool) -> bool:
        if interlock == "off" or not vision:  # --no-camera: nothing to watch with
            return False
        return vision.doorway_blocked(door_moving or interlock == "faces")

    def door_ack(cid: str, status: str, reason) -> None:
        if mqtt:
            mqtt.ack(cid, status, reason)

    def door_event(type_: str, message: str) -> None:
        if mqtt:
            mqtt.event(type_, message)
            mqtt.publish_telemetry()  # show the new door state right away, not at the next heartbeat

    def welcome():
        return vision.recognized_in_view() if vision else None

    door = DoorService(dcfg, doorway_blocked, door_ack, door_event, welcome)
    stoppers.append(door.stop)

    def door_fields() -> dict:
        d = door.door
        closed = d.door_closed()
        return {
            "door": None if d.state == "Unknown" else d.state,
            "doorClosed": closed,
            "positionConfirmed": d.state == CLOSED and closed is True,
            "commandId": d.command_id,
            "commandedServoAngle": None if d.angle is None else round(d.angle, 1),
            "actuatorEnabled": dcfg.enabled and dcfg.driver != "sim",
            # Countdown for the dashboard: seconds until the open door closes by itself (None = not counting)
            # and why it is open (remote = held from the dashboard, face, car = car just parked/left).
            "autoCloseInS": None if (t := d.seconds_to_close()) is None else round(t),
            "holdReason": d.hold_reason if d.state == "Open" else None,
            "waitingForCar": d.waiting_for_car,
        }

    ldr_dark_is_high = env.get("LDR_DARK_IS_HIGH", "0").strip().lower() in ("1", "true", "yes")

    bay: dict = {}

    def live_fields() -> dict:
        fields = door_fields()
        fields["enrolled"] = vision.enrolled() if vision else None  # names only, for the dashboard list
        # The LDR's direction depends on the wiring (node config.h LDR_DARK_IS_HIGH): the dashboard needs it
        # to turn the raw ADC value into a brightness percentage. Keep the two settings the same.
        fields["ldrDarkIsHigh"] = ldr_dark_is_high
        # Bay: the confirmed state right now (not only at the moment it changed) and the thresholds, so the
        # dashboard can draw the distance gauge. None until the first confirmed reading after start.
        svc = bay.get("parking")  # set once the parking service has started
        if svc:
            fields["occupied"] = svc.detector.state
            fields["occupiedSince"] = svc.detector.since  # when the current state was confirmed (UTC)
            fields["occupiedBelowCm"] = svc.cfg.occupied_mm / 10
            fields["vacantAboveCm"] = svc.cfg.vacant_mm / 10
        return fields

    telemetry.live = live_fields

    def on_command(cid: str, action: str, msg: dict):
        """Door commands go to the door controller; face enrollment commands to the camera."""
        if action in ("open", "close", "stop"):
            return door.door.request(cid, action)
        if not vision:
            return "rejected", "camera_off"
        name = str(msg.get("name", ""))
        if action == "cancel_enroll":
            vision.cancel_enrollment()
            return "completed", None
        if action == "delete_face":
            if not vision.remove_person(name):
                return "rejected", "not_enrolled"
            log.info("removed %s from the enrolled faces (dashboard)", name)
            if mqtt:
                mqtt.event("FACE_DELETED", name, command_id=cid)
                mqtt.publish_telemetry()
            return "completed", None
        # enroll: progress and the result arrive later as events + a final ack with the same commandId

        def progress(type_: str, message: str, info: dict) -> None:
            # info (step, hint code, counts) lets the dashboard speak the prompt: the person is looking at the
            # camera, not the screen. ENROLL_FAILED is sent once, by done() below.
            if mqtt and type_ != "ENROLL_FAILED":
                mqtt.event(type_, message, command_id=cid, enroll=info)

        def done(ok: bool, message: str) -> None:
            if mqtt:
                mqtt.event("ENROLL_DONE" if ok else "ENROLL_FAILED", message, command_id=cid,
                           enroll={"step": "done" if ok else "failed"})
                mqtt.ack(cid, "completed" if ok else "rejected", None if ok else "enroll_failed")
                mqtt.publish_telemetry()

        error = vision.start_enrollment(name, progress, done)
        return ("rejected", error) if error else ("accepted", None)

    # MQTT next, so the other parts can publish to it. The contract says: no live data or remote commands
    # until the clock is synced (stale timestamps would be rejected by the dashboard anyway).
    mcfg = MqttConfig.from_env(env)
    if mcfg and synced:
        mqtt = MqttLink(mcfg, telemetry, on_command=on_command, simulated=dcfg.driver == "sim").start()
        stoppers.insert(0, mqtt.stop)
    elif mcfg:
        log.warning("MQTT not started: clock not synced")
    else:
        log.info("MQTT off (MQTT_HOST not set)")

    pcfg = ParkingConfig.from_env(env)

    def on_parking(occupied: bool, distance_mm) -> None:
        telemetry.update(occupied=occupied)
        door.door.parking_changed(occupied)
        if mqtt:
            mqtt.event("OCCUPANCY_CHANGED", "occupied" if occupied else "vacant")

    parking = ParkingService(api, pcfg, on_change=on_parking).start()
    bay["parking"] = parking
    stoppers.append(parking.stop)
    # Environment history for the dashboard's 24 h chart (M5): one averaged row every READINGS_EVERY_S.
    readings = ReadingsRecorder(api, pcfg.node_id, float(env.get("READINGS_EVERY_S", "120"))).start()
    stoppers.append(readings.stop)

    log.info("parking: node %d, car at <= %g cm, empty at >= %g cm, change after %d readings%s",
             pcfg.node_id, pcfg.occupied_mm / 10, pcfg.vacant_mm / 10, pcfg.confirm,
             f" over {pcfg.confirm_s:g} s" if pcfg.confirm_s else "")

    # Bay sensor (HC-SR04): on the sensor node (default) or wired to the Pi itself (ULTRASONIC_SOURCE=pi),
    # e.g. when the node board cannot supply the sensor's 5 V. Same parking logic either way.
    pi_ultrasonic = None
    if env.get("ULTRASONIC_SOURCE", "node").strip().lower() == "pi":
        from ultrasonic import PiUltrasonic

        def on_pi_distance(mm) -> None:
            telemetry.update(distanceCm=None if mm is None else mm / 10)
            parking.on_distance(pcfg.node_id, mm)

        pi_ultrasonic = PiUltrasonic(int(env.get("PI_US_TRIG", "23")), int(env.get("PI_US_ECHO", "24")),
                                     on_pi_distance, float(env.get("PI_US_PERIOD_S", "1"))).start()
        stoppers.insert(0, pi_ultrasonic.stop)

    def on_message(node_id: int, seq: int, decoded: object, addr) -> None:
        # Runs on the node-rx thread: keep it quick. Uploads happen on the uploader threads.
        if node_id != pcfg.node_id:
            return  # the dashboard shows one garage: only the main node (fake nodes 2/3 are link tests)
        if isinstance(decoded, gp.Ultrasonic) and pi_ultrasonic:
            return  # the bay sensor is on the Pi (ULTRASONIC_SOURCE=pi): ignore the node's ultrasonic frames
        telemetry.update(**node_telemetry(decoded))
        if isinstance(decoded, gp.Ultrasonic):
            parking.on_distance(node_id, decoded.distance_mm)
        elif isinstance(decoded, gp.Readings):
            readings.add(node_id, decoded.temperature_c, decoded.humidity_pct, decoded.ldr_raw)

    beacon_to = None if args.beacon_to == "off" else (args.beacon_to, gp.UDP_NODE_PORT)
    link = NodeLinkServer(on_message=on_message, beacon_to=beacon_to).start()
    stoppers.insert(0, link.stop)

    if not args.no_camera:
        # Imported here so the gateway still runs on a machine without OpenCV when --no-camera is used.
        from snapshots import RECOGNIZED, UNKNOWN, SnapshotService, encode_snapshot
        from discord_alerts import from_env as discord_from_env
        from vision import Vision, VisionConfig

        snapshots = SnapshotService(api).start()
        stoppers.append(snapshots.stop)
        discord_alerts = discord_from_env(env)
        discord_bot = None
        if discord_alerts:
            from discord_bot import from_env as discord_bot_from_env

            def discord_door_action(action: str):
                return door.door.request(uuid.uuid4().hex, action)

            discord_bot = discord_bot_from_env(discord_alerts.config, env, discord_door_action)
            if discord_bot:
                discord_bot.start()
                stoppers.insert(0, discord_bot.stop)
                snapshots.on_uploaded(discord_bot.enqueue_alert)
                log.info("Discord Bot: reaction controls enabled")
            else:
                snapshots.on_uploaded(discord_alerts.on_snapshot_uploaded)
                log.info("Discord alerts: webhook enabled for unknown faces")

        # eventId of the last "unknown visitor" event: if the same visit is recognised a moment later
        # (VisitDecider.late), the recognised event replaces it on the dashboard.
        last_unknown = {"event_id": None}
        replaced = {}  # event_id of a late recognition -> the unknown event it replaces (kept for the photo update)

        def face_event(meta, image_url=None) -> None:
            if mqtt:
                known = meta["event_type"] == RECOGNIZED
                mqtt.event("FACE_MATCHED" if known else "FACE_UNKNOWN",
                           str(meta["face_name"]) if known else "unknown visitor", image_url,
                           event_id=str(meta["event_id"]), replaces_event_id=replaced.get(str(meta["event_id"])))

        def on_uploaded(meta, image_url: str) -> None:
            # Same eventId as the instant event: the dashboard adds the photo to that entry.
            face_event(meta, image_url)

        snapshots.on_uploaded(on_uploaded)

        def on_decision(decision, frame, boxes) -> None:
            kind, name, score = decision
            late = vision.decider.late if vision else False
            label = name if kind == "RECOGNIZED" else "UNKNOWN"
            log.info("face at the entrance: %s (score %.3f)%s", label, score,
                     " - corrects the earlier UNKNOWN" if late else "")
            if kind == "RECOGNIZED" and door.door.face_recognized(name):  # M4 closed loop: face -> door
                log.info("door opening for %s", name)
            meta = snapshots.submit(RECOGNIZED if kind == "RECOGNIZED" else UNKNOWN, name, score,
                                    encode_snapshot(frame, boxes, label))
            if kind == "UNKNOWN":
                last_unknown["event_id"] = str(meta["event_id"])
            elif late and last_unknown["event_id"]:
                replaced[str(meta["event_id"])] = last_unknown["event_id"]
                if discord_alerts:
                    discord_alerts.cancel_event(last_unknown["event_id"])
                if discord_bot:
                    discord_bot.cancel_event(last_unknown["event_id"])
                if len(replaced) > 50:
                    replaced.pop(next(iter(replaced)))
            face_event(meta)  # show the visitor on the dashboard now; the photo follows after upload

        vision = Vision(VisionConfig.from_env(env), on_decision).start()
        stoppers.insert(0, vision.stop)

    door.start()

    try:
        last_frames, last_t = 0, time.monotonic()
        while True:
            time.sleep(args.stats_every)
            link.log_stats()
            if vision:
                now = time.monotonic()
                log.info("vision: %.1f FPS", (vision.frames - last_frames) / (now - last_t))
                last_frames, last_t = vision.frames, now
            if mqtt:
                log.info("mqtt: %s", "connected" if mqtt.connected.is_set() else "NOT connected")
            if dcfg.enabled:
                log.info("door: %s, hall %s", door.door.state, door.door.door_closed())
    except KeyboardInterrupt:
        pass
    finally:
        for stop in stoppers:
            stop()


if __name__ == "__main__":
    main()
