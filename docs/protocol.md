# Protocols

## Node -> Gateway

Defined in `shared/protocol/garage_protocol.h` (C, node) and `gateway-pi/garage_protocol.py` (Python, gateway); both are checked against `shared/protocol/test-vectors.json`.

**Transport: Wi-Fi UDP** (from 29 Nov 2026), one frame per datagram. Node and gateway join the same hotspot.

| What | Value |
|---|---|
| Gateway listens on | UDP **47000** (`GP_UDP_GATEWAY_PORT`) |
| Node socket | UDP **47001** (`GP_UDP_NODE_PORT`); frames are sent from it and ACKs come back to it |
| ACK | sent by the gateway to the address and port the frame came from |
| Discovery beacon | gateway broadcasts `"SGGW"` + version (1 byte) + gateway port (uint16 LE), 7 bytes, to port 47001 every 2 s. The node learns the gateway IP from it. `GATEWAY_IP` in the node's `secrets.h` forces a fixed address |
| Wi-Fi credentials | node `include/secrets.h` (git-ignored; template `secrets.example.h`) |

Earlier transports: wired UART (16–18 Nov, removed), ESP-NOW to the ESP32-S3 gateway (18–29 Nov, replaced because the Pi has no ESP-NOW). Both are in git history.

Verified on the bench, 18 Nov 2026 (node DOIT + old ESP32-S3 gateway, ESP-NOW channel 1): 22/22 test frames and 21/21 ultrasonic frames ACKed on the first try, `delivery=100.0%`, `lost=0`. A short run, not yet the repeated metric runs for the report.

| Byte | Field |
|---|---|
| 0 | SOF `0xA5` |
| 1 | Version (1) |
| 2 | Type: `0x01` READINGS, `0x02` ULTRASONIC, `0x80` ACK, `0x81` NACK |
| 3 | Node ID |
| 4-5 | Sequence number (LE) |
| 6 | Payload length |
| 7.. | Payload |
| last 2 | CRC16-CCITT over bytes 1..end of payload (LE) |

### Payloads (little-endian, packed)

| Type | Payload | Bytes |
|---|---|---|
| READINGS `0x01` | `int16 temp_c_x100, uint16 humidity_x100, uint16 ldr_raw, uint16 eco2_ppm, uint16 tvoc_ppb, uint8 aqi, uint8 led_on` | 12 |
| ULTRASONIC `0x02` | `uint16 distance_mm, uint8 status` (0 = OK, 1 = no echo) | 3 |
| ACK `0x80` | none (NODE_ID + SEQ identify the frame being acknowledged) | 0 |

### Rules
- Node sends ULTRASONIC every 1 s and READINGS every 5 s (switches + periods in `sensor-node/include/config.h`).
- After each send the node waits 150 ms for an ACK and resends the same frame (same SEQ) up to 3 more times. While the node has no Wi-Fi or no gateway yet, frames are counted as sent but undelivered, so the gap shows up as loss.
- SEQ is one counter per node for all message types. The gateway ACKs every valid frame (duplicates too, since the first ACK may have been lost), drops a repeated SEQ, and counts SEQ gaps as lost frames. SEQ 0 after a higher SEQ = node reboot, not loss.
- Code: node `sensor-node/src/link.cpp`, gateway `gateway-pi/node_link.py`, simulated nodes `tools/fake_node.py` (see `gateway-pi/README.md`).

Link check without sensors: set `FEATURE_LINK_TEST 1` (and `FEATURE_ULTRASONIC 0`) in the node's `config.h` to send a counting test pattern. The node's onboard LED flashes once per ACKed frame. Without the node board at all: `tools/fake_node.py`.

Delivery rate (node `delivered a/b`, gateway `delivery=`) is the packet delivery metric for the report: repeat runs and record mean/min/max in `docs/test-plan.md`.

## Gateway -> Cloud

### MQTT topics (draft)
| Topic | Direction | Payload |
|---|---|---|
| `garage/<gw>/node/<id>/readings` | gw -> cloud | JSON readings + ts + seq |
| `garage/<gw>/status` | gw -> cloud | door state, bay occupied, door closed (hall), online (retained) |
| `garage/<gw>/events` | gw -> cloud | door opened/closed, face matched/rejected, fault |
| `garage/<gw>/door/cmd` | cloud -> gw | `open` / `close` / `stop` |

### ประวัติช่องจอดรถ
Gateway ส่ง `POST /api/parking` ผ่าน HTTPS ไปยัง Backend ที่บันทึกลง Supabase ดู [สัญญา API และการตั้งค่า](../README.md#cloud-setup)

### LINE alerts (draft)
Door fault/timeout, unknown face at the entrance, door left open, node offline.
