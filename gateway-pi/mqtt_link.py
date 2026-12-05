"""MQTT over TLS between the Pi gateway and the cloud broker (rubric M5 live data, E5), following
docs/integration-contract.md and docs/mqtt-schema.json so the dashboard needs no changes to read it.

Topics: <TOPIC_PREFIX>/<deviceId>/{telemetry,status,command,ack,event} (contract_generated.py).
- status: retained, every HEARTBEAT_MS; the broker publishes the Last Will (online:false) if the Pi vanishes
- telemetry: snapshot every HEARTBEAT_MS. Values older than STALE_MS are sent as null, never as old data
- event: face visits (with the snapshot's imageUrl), parking changes
- command: open / close / stop from the dashboard, checked by CommandGuard, answered on ack

Commands are never trusted just because they arrived: retained messages, wrong device, stale or future
timestamps, replays and duplicates are rejected (design review issue 4). Until the door controller exists,
every valid motion command is rejected with actuator_disabled_no_wiring_or_feedback.
"""

from __future__ import annotations

import json
import logging
import ssl
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, Optional, Tuple

import contract_generated as contract

log = logging.getLogger("mqtt")

ACTIONS = ("open", "close", "stop")
# Face enrollment from the dashboard: {"action": "enroll" | "delete_face", "name": "<a-z0-9_->"}
FACE_ACTIONS = ("enroll", "delete_face", "cancel_enroll")
MAX_COMMAND_BYTES = 1024
RECENT_COMMANDS = 32


def utc_iso(ts: Optional[float] = None) -> str:
    dt = datetime.fromtimestamp(time.time() if ts is None else ts, timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(text: object) -> Optional[float]:
    """Canonical UTC only (YYYY-MM-DDTHH:MM:SS.sssZ, what the browser's toISOString() sends)."""
    if not isinstance(text, str) or len(text) != 24 or not text.endswith("Z"):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


@dataclass(frozen=True)
class MqttConfig:
    host: str
    username: str
    password: str
    device_id: str = "garage-01"
    port: int = 8883
    tls: bool = True  # only a broker on this machine (local tests) may run without TLS

    @staticmethod
    def from_env(env: Dict[str, str]) -> Optional["MqttConfig"]:
        """None when MQTT_HOST is not set (the gateway then runs without MQTT)."""
        if not env.get("MQTT_HOST"):
            return None
        missing = [k for k in ("MQTT_USERNAME", "MQTT_PASSWORD") if not env.get(k)]
        if missing:
            raise SystemExit(f"Set {', '.join(missing)} in gateway-pi/.env")
        host = env["MQTT_HOST"].strip()
        for prefix in ("mqtts://", "ssl://", "wss://"):
            host = host[len(prefix):] if host.startswith(prefix) else host
        host = host.split(":")[0].rstrip("/")
        tls = env.get("MQTT_TLS", "1") != "0"
        if not tls and host not in ("127.0.0.1", "localhost"):
            raise SystemExit("MQTT_TLS=0 is only allowed for a broker on this machine (passwords would travel in clear text)")
        return MqttConfig(host, env["MQTT_USERNAME"], env["MQTT_PASSWORD"],
                          env.get("API_GATEWAY_ID", "garage-01"), int(env.get("MQTT_PORT", "8883")), tls)

    def topic(self, suffix: str) -> str:
        return f"{contract.TOPIC_PREFIX}/{self.device_id}/{suffix}"


class CommandGuard:
    """Validates dashboard commands. Pure logic with an injectable clock, so every rule is unit-tested.

    check() returns (commandId or None, action or None, rejection reason or None):
    - no commandId: the packet is unreadable, nothing is acked (we never invent an ID)
    - reason set: ack 'rejected' with that reason
    - otherwise the command is valid and can go to the door controller
    """

    def __init__(self, device_id: str, clock: Callable[[], float] = time.time) -> None:
        self.device_id = device_id
        self.clock = clock
        self.session_start = 0.0  # commands must be newer than the current broker session
        self.watermark = 0.0  # newest accepted command time: equal or older times are replays
        self._recent: "OrderedDict[str, None]" = OrderedDict()

    def new_session(self) -> None:
        self.session_start = self.clock()

    def check(self, payload: bytes, retained: bool) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        cid, action, reason, _ = self.check_full(payload, retained)
        return cid, action, reason

    def check_full(self, payload: bytes, retained: bool
                   ) -> Tuple[Optional[str], Optional[str], Optional[str], Dict[str, object]]:
        """Like check(), plus the decoded message (e.g. the name for enroll)."""
        msg: Dict[str, object] = {}
        cid, action, reason = self._check(payload, retained, msg)
        return cid, action, reason, msg

    def _check(self, payload: bytes, retained: bool, out_msg: Dict[str, object]):
        if len(payload) > MAX_COMMAND_BYTES:
            return None, None, None
        try:
            msg = json.loads(payload)
        except ValueError:
            return None, None, None
        if not isinstance(msg, dict):
            return None, None, None
        out_msg.update(msg)
        cid = msg.get("commandId")
        if not isinstance(cid, str) or not 1 <= len(cid) <= 128:
            return None, None, None
        action = msg.get("action")
        if retained:
            return cid, None, "retained_command"
        if msg.get("schemaVersion") != contract.SCHEMA_VERSION or msg.get("deviceId") != self.device_id:
            return cid, None, "wrong_device_or_version"
        if action not in ACTIONS + FACE_ACTIONS or msg.get("timeSynced") is not True:
            return cid, None, "invalid_command"
        if action in ("enroll", "delete_face"):
            from enrollment import valid_name

            if not valid_name(msg.get("name")):
                return cid, None, "invalid_name"
        sent = parse_utc(msg.get("timestamp"))
        now = self.clock()
        if sent is None or now - sent > contract.COMMAND_TTL_MS / 1000 or sent - now > contract.FUTURE_SKEW_MS / 1000:
            return cid, None, "expired_or_future_command"
        if cid in self._recent:
            return cid, None, "duplicate_command"
        if sent < self.session_start - contract.FUTURE_SKEW_MS / 1000 or sent <= self.watermark:
            return cid, None, "stale_command"
        self._recent[cid] = None
        while len(self._recent) > RECENT_COMMANDS:
            self._recent.popitem(last=False)
        self.watermark = sent
        return cid, action, None


class Telemetry:
    """Latest value of each telemetry field with the time it was set. Stale values are sent as null."""

    FIELDS = ("door", "doorClosed", "occupied", "distanceCm", "temperature", "humidity", "ldrRaw", "ledOn",
              "aqi", "tvocPpb", "eco2Ppm", "commandedServoAngle")

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._values: Dict[str, Tuple[object, float]] = {}
        self.command_id: Optional[str] = None
        self.position_confirmed = False
        self.actuator_enabled = False
        # Live fields read at publish time (the door controller), never stale: they describe "now".
        self.live: Optional[Callable[[], Dict[str, object]]] = None

    def update(self, **fields: object) -> None:
        now = self.clock()
        with self._lock:
            for key, value in fields.items():
                if key not in self.FIELDS:
                    raise KeyError(key)
                self._values[key] = (value, now)

    def snapshot(self) -> Dict[str, object]:
        now = self.clock()
        with self._lock:
            out = {
                k: (v[0] if (v := self._values.get(k)) and now - v[1] <= contract.STALE_MS / 1000 else None)
                for k in self.FIELDS
            }
        out.update(commandId=self.command_id, positionConfirmed=self.position_confirmed,
                   actuatorEnabled=self.actuator_enabled)
        if self.live:
            out.update(self.live())
        return out


# (commandId, action, validated message) -> (first ack status, reason)
CommandHandler = Callable[[str, str, Dict[str, object]], Tuple[str, Optional[str]]]


def reject_no_door(command_id: str, action: str, msg: Optional[Dict[str, object]] = None) -> Tuple[str, Optional[str]]:
    return "rejected", "actuator_disabled_no_wiring_or_feedback"


class MqttLink:
    def __init__(self, cfg: MqttConfig, telemetry: Telemetry, on_command: CommandHandler = reject_no_door,
                 simulated: bool = False) -> None:
        import paho.mqtt.client as mqtt  # imported here so the rest of the gateway runs without paho

        self.cfg, self.telemetry, self.on_command, self.simulated = cfg, telemetry, on_command, simulated
        self.guard = CommandGuard(cfg.device_id)
        self.connected = threading.Event()
        self._stop = threading.Event()
        self._heartbeat = threading.Thread(target=self._heartbeat_loop, name="mqtt-heartbeat", daemon=True)

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"garage-gw-{cfg.device_id}-{uuid.uuid4().hex[:8]}",
            protocol=mqtt.MQTTv311,
            clean_session=True,  # no stored commands from before this session
        )
        self.client.username_pw_set(cfg.username, cfg.password)
        if cfg.tls:
            self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)  # system CAs + hostname
        self.client.will_set(
            cfg.topic("status"),
            json.dumps(self._envelope(online=False, reason="last_will", timestamp=None, timeSynced=False)),
            qos=0, retain=True,
        )
        self.client.reconnect_delay_set(1, 30)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _envelope(self, **fields: object) -> Dict[str, object]:
        msg: Dict[str, object] = {
            "schemaVersion": contract.SCHEMA_VERSION, "deviceId": self.cfg.device_id,
            "timestamp": utc_iso(), "timeSynced": True, "simulatedHardware": self.simulated,
        }
        msg.update(fields)
        return msg

    def start(self) -> "MqttLink":
        log.info("connecting to %s:%d as %s", self.cfg.host, self.cfg.port, self.cfg.username)
        self.client.connect_async(self.cfg.host, self.cfg.port, keepalive=10)
        self.client.loop_start()  # paho's own thread; it reconnects by itself
        self._heartbeat.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self.connected.is_set():
            # A clean shutdown is not a crash: say offline ourselves (the broker only sends the Will on a crash).
            info = self.client.publish(self.cfg.topic("status"),
                                       json.dumps(self._envelope(online=False, reason="shutdown")), retain=True)
            info.wait_for_publish(2)
        self.client.disconnect()
        self.client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.error("broker refused the connection: %s (check MQTT_USERNAME / MQTT_PASSWORD)", reason_code)
            return
        self.guard.new_session()
        client.subscribe(self.cfg.topic("command"), qos=0)
        self.connected.set()
        log.info("connected, listening for commands on %s", self.cfg.topic("command"))
        self._publish_status()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        self.connected.clear()
        if not self._stop.is_set():
            log.warning("disconnected (%s), reconnecting...", reason_code)

    def _on_message(self, client, userdata, msg) -> None:
        cid, action, reason, body = self.guard.check_full(msg.payload, bool(msg.retain))
        if cid is None:
            log.warning("ignored an unreadable command (%d bytes)", len(msg.payload))
            return
        self.ack(cid, "received")
        if reason:
            log.warning("command %s rejected: %s", cid, reason)
            self.ack(cid, "rejected", reason)
            return
        status, why = self.on_command(cid, action, body)
        log.info("command %s %s -> %s%s", cid, action, status, f" ({why})" if why else "")
        self.ack(cid, status, why)

    def ack(self, command_id: str, status: str, reason: Optional[str] = None) -> None:
        fields: Dict[str, object] = {"commandId": command_id, "status": status}
        if reason:
            fields["reason"] = reason
        self._publish("ack", self._envelope(**fields))

    def event(self, type_: str, message: str, image_url: Optional[str] = None,
              command_id: Optional[str] = None, event_id: Optional[str] = None,
              replaces_event_id: Optional[str] = None, enroll: Optional[Dict[str, object]] = None) -> None:
        """event_id lets a later event update an earlier one on the dashboard (e.g. add the photo).
        replaces_event_id: this event corrects an earlier one (an "unknown visitor" later recognised).
        enroll: structured enrollment step/hint for the dashboard's guide (voice prompts, big arrows)."""
        fields: Dict[str, object] = {"type": type_, "message": message, "commandId": command_id}
        if event_id:
            fields["eventId"] = event_id
        if replaces_event_id:
            fields["replacesEventId"] = replaces_event_id
        if enroll:
            fields["enroll"] = enroll
        if image_url and image_url.startswith("https://"):
            fields["imageUrl"] = image_url
        self._publish("event", self._envelope(**fields))

    def publish_telemetry(self) -> None:
        """Send a telemetry snapshot now (e.g. right after the door changes state), besides the heartbeat."""
        self._publish("telemetry", self._envelope(**self.telemetry.snapshot()))

    def _publish_status(self) -> None:
        self._publish("status", self._envelope(online=True), retain=True)

    def _publish(self, suffix: str, msg: Dict[str, object], retain: bool = False) -> None:
        if not self.connected.is_set():
            return  # live data only: history goes through the HTTPS outbox, not MQTT replay (contract)
        self.client.publish(self.cfg.topic(suffix), json.dumps(msg, separators=(",", ":")), qos=0, retain=retain)

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(contract.HEARTBEAT_MS / 1000):
            self._publish_status()
            self.publish_telemetry()
