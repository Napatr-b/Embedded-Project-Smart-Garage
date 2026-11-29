# Protocols

## Node -> Gateway

Defined in `shared/protocol/garage_protocol.h`. One frame per packet. Current transport: **ESP-NOW** (since 18 Nov 2026); the node broadcasts until the first ACK, then unicasts to the gateway MAC and hops Wi-Fi channels after `ESPNOW_MISSES_BEFORE_HOP` unanswered messages. The Raspberry Pi 5 gateway has no ESP-NOW, so the transport moves to Wi-Fi UDP (decision D1 in [PLAN.md](PLAN.md)); the frame, ACK/retry and dedupe rules below stay the same. The original wired UART link was removed on 29 Nov 2026 (in git history).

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
- After each send the node waits 100 ms for an ACK and resends the same frame (same SEQ) up to 3 more times.
- SEQ is one counter per node for all message types. The gateway ACKs every valid frame (duplicates too, since the first ACK may have been lost), drops a repeated SEQ, and counts SEQ gaps as lost frames. SEQ 0 after a higher SEQ = node reboot, not loss.
- Code: node `sensor-node/src/link.cpp`. The old ESP32-S3 receiver (`gateway/src/node_link.cpp`) is kept under git tag `esp32s3-gateway` as the reference for the Python port.

Link check without sensors: set `FEATURE_LINK_TEST 1` (and `FEATURE_ULTRASONIC 0`) in the node's `config.h` to send a counting test pattern. The node's onboard LED flashes once per ACKed frame.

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
Gateway ส่ง `POST /api/parking` ผ่าน HTTPS ไปยัง Backend ที่บันทึกลง Supabase ดู [สัญญา API และการตั้งค่า](parking-mvp.md)

### LINE alerts (draft)
Door fault/timeout, unknown face at the entrance, door left open, node offline.
