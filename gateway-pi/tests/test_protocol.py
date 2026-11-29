"""The Python frame code must match the C code the ESP32 node runs (shared/protocol/test-vectors.json)."""

import json
from pathlib import Path

import pytest

import garage_protocol as gp

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "shared/protocol/test-vectors.json").read_text(encoding="utf-8")
)
FRAMES = {v["name"]: bytes.fromhex(v["hex"]) for v in VECTORS["frames"]}


def test_crc_matches_c_reference():
    assert f"{gp.crc16(b'123456789'):04x}" == VECTORS["crc16_123456789"] == "29b1"


@pytest.mark.parametrize("vector", VECTORS["frames"], ids=lambda v: v["name"])
def test_parse_c_frames(vector):
    frame = gp.parse_frame(bytes.fromhex(vector["hex"]))
    assert (frame is not None) == vector["valid"]


def test_build_matches_c_bytes():
    us = gp.encode_ultrasonic(gp.Ultrasonic(1534))
    assert gp.build_frame(gp.MSG_ULTRASONIC, 1, 12, us) == FRAMES["ultrasonic node=1 seq=12 dist=1534mm"]
    assert gp.build_frame(gp.MSG_ACK, 1, 12) == FRAMES["ack node=1 seq=12"]
    r = gp.Readings(29.5, 63.12, 1820, 540, 125, 2, True)
    name = "readings node=2 seq=65535 T=29.50 H=63.12 ldr=1820 eco2=540 tvoc=125 aqi=2 led=1"
    assert gp.build_frame(gp.MSG_READINGS, 2, 65535, gp.encode_readings(r)) == FRAMES[name]


def test_decode_payloads():
    us = gp.decode_payload(gp.parse_frame(FRAMES["ultrasonic node=1 seq=12 dist=1534mm"]))
    assert us == gp.Ultrasonic(1534) and us.distance_cm == 153.4
    none = gp.parse_frame(FRAMES["ultrasonic node=1 seq=300 no echo"])
    assert none.seq == 300 and gp.decode_payload(none) == gp.Ultrasonic(None)
    cold = gp.parse_frame(FRAMES["readings node=3 seq=7 T=-1.25 H=40.00 ldr=4095 eco2=400 tvoc=0 aqi=1 led=0"])
    assert gp.decode_payload(cold) == gp.Readings(-1.25, 40.0, 4095, 400, 0, 1, False)


def test_wrong_payload_length_is_not_decoded():
    frame = gp.parse_frame(gp.build_frame(gp.MSG_ULTRASONIC, 1, 0, b"\x01\x02"))
    assert frame is not None and gp.decode_payload(frame) is None


def test_beacon_round_trip():
    beacon = gp.build_beacon(47000)
    assert len(beacon) == gp.BEACON_LEN and beacon[:4] == b"SGGW"
    assert gp.parse_beacon(beacon) == 47000
    assert gp.parse_beacon(b"SGGW\x02\x98\xb7") is None
    assert gp.parse_beacon(FRAMES["ack node=1 seq=12"]) is None
