import json
import os
import socket
import threading
import time

import pytest

import contract_generated as contract
from mqtt_link import CommandGuard, MqttConfig, MqttLink, Telemetry, parse_utc, utc_iso

NOW = 1_796_000_000.0  # a fixed "now" for the guard's clock


def cmd(cid="c1", action="open", ts=NOW - 1, **extra):
    msg = {"schemaVersion": contract.SCHEMA_VERSION, "deviceId": "garage-01", "timestamp": utc_iso(ts),
           "timeSynced": True, "commandId": cid, "action": action}
    msg.update(extra)
    return json.dumps(msg).encode()


@pytest.fixture
def guard():
    g = CommandGuard("garage-01", clock=lambda: NOW)
    g.session_start = NOW - 60
    return g


def test_valid_command_passes_once(guard):
    assert guard.check(cmd(), False) == ("c1", "open", None)
    assert guard.check(cmd(), False) == ("c1", None, "duplicate_command")


def test_retained_is_rejected_even_if_valid(guard):
    assert guard.check(cmd(), True) == ("c1", None, "retained_command")


@pytest.mark.parametrize("ts", [NOW - 9, NOW + 3])  # TTL 8 s, future skew 2 s
def test_expired_or_future(guard, ts):
    assert guard.check(cmd(ts=ts), False)[2] == "expired_or_future_command"


def test_replay_with_new_id_but_old_time_is_rejected(guard):
    guard.check(cmd("c1", ts=NOW - 1), False)
    assert guard.check(cmd("c2", ts=NOW - 2), False)[2] == "stale_command"
    assert guard.check(cmd("c3", ts=NOW - 0.5), False)[1] == "open"


def test_command_from_before_this_session_is_rejected(guard):
    guard.session_start = NOW - 1
    assert guard.check(cmd(ts=NOW - 5), False)[2] == "stale_command"


@pytest.mark.parametrize("bad, reason", [
    ({"deviceId": "garage-02"}, "wrong_device_or_version"),
    ({"schemaVersion": 1}, "wrong_device_or_version"),
    ({"action": "explode"}, "invalid_command"),
    ({"timeSynced": False}, "invalid_command"),
])
def test_wrong_fields(guard, bad, reason):
    assert guard.check(cmd(**bad), False)[2] == reason


@pytest.mark.parametrize("payload", [b"not json", b"[]", json.dumps({"action": "open"}).encode(), b"x" * 2000])
def test_unreadable_packets_get_no_ack(guard, payload):
    assert guard.check(payload, False) == (None, None, None)


def test_utc_round_trip():
    assert parse_utc(utc_iso(NOW)) == pytest.approx(NOW, abs=0.001)
    assert parse_utc("2026-11-30T06:00:00Z") is None  # not the canonical 24-char form


def test_stale_telemetry_is_null():
    t = [0.0]
    tel = Telemetry(clock=lambda: t[0])
    tel.update(distanceCm=42.0, temperature=25.5)
    assert tel.snapshot()["distanceCm"] == 42.0
    t[0] = contract.STALE_MS / 1000 + 1
    snap = tel.snapshot()
    assert snap["distanceCm"] is None and snap["temperature"] is None and snap["door"] is None
    assert snap["actuatorEnabled"] is False and snap["positionConfirmed"] is False


def test_config():
    assert MqttConfig.from_env({}) is None
    cfg = MqttConfig.from_env({"MQTT_HOST": "mqtts://abc.s1.eu.hivemq.cloud:8883", "MQTT_USERNAME": "u",
                               "MQTT_PASSWORD": "p"})
    assert cfg.host == "abc.s1.eu.hivemq.cloud" and cfg.tls and cfg.topic("command") == "draft/smart-garage/garage-01/command"
    with pytest.raises(SystemExit):
        MqttConfig.from_env({"MQTT_HOST": "abc.hivemq.cloud", "MQTT_USERNAME": "u", "MQTT_PASSWORD": "p",
                             "MQTT_TLS": "0"})


# ---- end to end against a real broker on this machine (skipped when none is running)

BROKER_PORT = int(os.environ.get("TEST_MQTT_PORT", "18830"))


def _broker_up():
    try:
        socket.create_connection(("127.0.0.1", BROKER_PORT), 0.3).close()
        return True
    except OSError:
        return False


@pytest.mark.skipif(not _broker_up(), reason="no local MQTT broker on TEST_MQTT_PORT")
def test_end_to_end_with_local_broker():
    import paho.mqtt.client as mqtt

    cfg = MqttConfig("127.0.0.1", "garage-gateway", "pw", port=BROKER_PORT, tls=False)
    tel = Telemetry()
    tel.update(distanceCm=55.0)
    link = MqttLink(cfg, tel).start()
    got = {}
    done = threading.Event()

    web = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id="test-web")
    web.username_pw_set("garage-web", "pw")

    def on_message(client, userdata, msg):
        kind = msg.topic.rsplit("/", 1)[1]
        got.setdefault(kind, []).append(json.loads(msg.payload))
        acks = got.get("ack", [])
        if any(a["status"] == "rejected" for a in acks) and "telemetry" in got and "event" in got:
            done.set()

    web.on_message = on_message
    web.connect("127.0.0.1", BROKER_PORT)
    for suffix in ("telemetry", "status", "ack", "event"):
        web.subscribe(cfg.topic(suffix))
    web.loop_start()
    try:
        assert link.connected.wait(5)
        time.sleep(0.5)
        command = {"schemaVersion": 2, "deviceId": "garage-01", "timestamp": utc_iso(), "timeSynced": True,
                   "commandId": "e2e-1", "action": "open"}
        web.publish(cfg.topic("command"), json.dumps(command))
        link.event("FACE_MATCHED", "patr", "https://x.supabase.co/a.jpg")
        assert done.wait(contract.HEARTBEAT_MS / 1000 + 3)
        assert [a["status"] for a in got["ack"]] == ["received", "rejected"]
        assert got["ack"][1]["reason"] == "actuator_disabled_no_wiring_or_feedback"
        assert any(s["online"] for s in got["status"])  # the first may be the retained offline from a previous run
        assert got["telemetry"][0]["distanceCm"] == 55.0
        assert got["event"][0]["imageUrl"] == "https://x.supabase.co/a.jpg"
    finally:
        link.stop()
        time.sleep(0.3)
        web.loop_stop()
        web.disconnect()
    assert got["status"][-1]["online"] is False  # clean shutdown says offline
