"""Node <-> gateway frame protocol, Python side.

Byte-for-byte the same as shared/protocol/garage_protocol.h (used by the ESP32 node):

    [SOF 0xA5][VER][TYPE][NODE_ID][SEQ lo][SEQ hi][LEN][PAYLOAD x LEN][CRC lo][CRC hi]

CRC16-CCITT (poly 0x1021, init 0xFFFF) over VER .. end of PAYLOAD, little-endian.
shared/protocol/test-vectors.json holds frames produced by the C code; the tests check that this
module builds and parses exactly the same bytes. See docs/protocol.md.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Optional, Union

SOF = 0xA5
VERSION = 1
MAX_PAYLOAD = 32
HEADER_LEN = 7
CRC_LEN = 2

MSG_READINGS = 0x01
MSG_ULTRASONIC = 0x02
MSG_ACK = 0x80
MSG_NACK = 0x81

US_OK = 0
US_NO_ECHO = 1

# Wi-Fi UDP transport (garage_protocol.h: GP_UDP_*, GP_BEACON_*)
UDP_GATEWAY_PORT = 47000
UDP_NODE_PORT = 47001
BEACON_MAGIC = b"SGGW"
BEACON_LEN = 7

_READINGS = struct.Struct("<hHHHHBB")  # gp_readings_t, 12 bytes
_ULTRASONIC = struct.Struct("<HB")  # gp_ultrasonic_t, 3 bytes


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def build_frame(msg_type: int, node_id: int, seq: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    body = bytes([VERSION, msg_type, node_id, seq & 0xFF, (seq >> 8) & 0xFF, len(payload)]) + payload
    return bytes([SOF]) + body + struct.pack("<H", crc16(body))


@dataclass(frozen=True)
class Frame:
    msg_type: int
    node_id: int
    seq: int
    payload: bytes


def parse_frame(data: bytes) -> Optional[Frame]:
    """Returns the frame if `data` is exactly one valid frame (one UDP datagram), else None."""
    if len(data) < HEADER_LEN + CRC_LEN or data[0] != SOF or data[1] != VERSION:
        return None
    length = data[6]
    if length > MAX_PAYLOAD or len(data) != HEADER_LEN + length + CRC_LEN:
        return None
    (received,) = struct.unpack_from("<H", data, HEADER_LEN + length)
    if crc16(data[1 : HEADER_LEN + length]) != received:
        return None
    seq = data[4] | (data[5] << 8)
    return Frame(data[2], data[3], seq, bytes(data[HEADER_LEN : HEADER_LEN + length]))


@dataclass(frozen=True)
class Readings:
    temperature_c: float
    humidity_pct: float
    ldr_raw: int
    eco2_ppm: int
    tvoc_ppb: int
    aqi: int
    led_on: bool


@dataclass(frozen=True)
class Ultrasonic:
    distance_mm: Optional[int]  # None when there was no echo

    @property
    def distance_cm(self) -> Optional[float]:
        return None if self.distance_mm is None else self.distance_mm / 10


def decode_payload(frame: Frame) -> Union[Readings, Ultrasonic, None]:
    """Decodes READINGS / ULTRASONIC payloads. Returns None for other types or a wrong length."""
    if frame.msg_type == MSG_READINGS and len(frame.payload) == _READINGS.size:
        t, h, ldr, eco2, tvoc, aqi, led = _READINGS.unpack(frame.payload)
        return Readings(t / 100, h / 100, ldr, eco2, tvoc, aqi, bool(led))
    if frame.msg_type == MSG_ULTRASONIC and len(frame.payload) == _ULTRASONIC.size:
        dist, status = _ULTRASONIC.unpack(frame.payload)
        return Ultrasonic(dist if status == US_OK else None)
    return None


def encode_readings(r: Readings) -> bytes:
    return _READINGS.pack(
        round(r.temperature_c * 100),
        round(r.humidity_pct * 100),
        r.ldr_raw,
        r.eco2_ppm,
        r.tvoc_ppb,
        r.aqi,
        int(r.led_on),
    )


def encode_ultrasonic(u: Ultrasonic) -> bytes:
    if u.distance_mm is None:
        return _ULTRASONIC.pack(0, US_NO_ECHO)
    return _ULTRASONIC.pack(u.distance_mm, US_OK)


def build_beacon(gateway_port: int = UDP_GATEWAY_PORT) -> bytes:
    return BEACON_MAGIC + bytes([VERSION]) + struct.pack("<H", gateway_port)


def parse_beacon(data: bytes) -> Optional[int]:
    """Returns the gateway port announced in a beacon, or None if `data` is not a beacon."""
    if len(data) != BEACON_LEN or data[:4] != BEACON_MAGIC or data[4] != VERSION:
        return None
    return struct.unpack_from("<H", data, 5)[0]
