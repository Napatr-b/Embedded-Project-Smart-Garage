# Smart Garage: plan to the final demo

Updated 29 Nov 2026. Final demo, report (≤10 pages), video and repo link are due **Tue 8 Dec 2026**.
The current design is in [Smart_Garage_Handoff.md](Smart_Garage_Handoff.md). This file covers what is left and in what order.
Reviews from 28 Nov: [Pi gateway design review](pi-gateway-design-review.md) · [Tech debt review](tech-debt-review.md).

## Where we are (28 Nov)

| Area | Status |
|---|---|
| Checkpoint video (20 Nov) | Submitted |
| Node → ESP32-S3 gateway over ESP-NOW | **Verified on the bench** (18 Nov): 22/22 + 21/21 frames ACKed first try, 100 % delivery. One short run only |
| Frame protocol (node ID, SEQ, CRC16, ACK/retry, dedupe) | Written, used on both boards. Kept for the Pi |
| Node ultrasonic (bay occupancy) | Working on the node, sent every 1 s |
| Dashboard (React/Vite), MQTT contract, Supabase parking API | Built, unit-tested, parking API tested in mock mode. Not deployed. Needs rework, see below |
| ESP32-S3 gateway firmware (ESP-IDF) | **Removed 29 Nov**, kept under git tag `esp32s3-gateway` (door state machine, command guard, node link receiver to port) |
| OV2640 camera on the ESP32-S3 | **Did not work.** No progress since 23 Nov. Replaced by Pi 5 + USB webcam |
| Node environment sensors (DHT22, LDR, ENS160), LED | Code stubs only, not wired (`FEATURE_ENV 0`) |
| Servo, door, hall sensor, Face Recognition, LINE, MQTT broker, Vercel deploy | Not started / not tested |

## Decisions made on 28 Nov

1. **Gateway = Raspberry Pi 5 + USB webcam.** Python on Raspberry Pi OS (64-bit). The ESP32-S3 `gateway/` and `camera-test/` were removed on 29 Nov 2026 and kept under git tag `esp32s3-gateway`.
2. **One ultrasonic, on the Sensor Node**, for bay occupancy only. The webcam itself detects someone at the entrance.
3. **Door = top-hinged flap (like a trapdoor).** A servo at the top swings it outward. No rails.
4. **Hall effect sensor replaces the IR sensor.** Magnet on the door, confirms "closed".

## Decisions still needed

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | Node ↔ Pi link (the Pi has no ESP-NOW) | **A. Wi-Fi UDP**: node and Pi on the same hotspot, same frames + ACK over UDP. **B. ESP32-S3 as a radio bridge**: keeps the verified ESP-NOW link, S3 forwards frames to the Pi over USB serial. **C. Wired UART** to the Pi | **A**: one less board, small change in `link.cpp`, and Wi-Fi on the node makes OTA (E6) easy. B is the fallback if the hotspot is unreliable |
| D2 | Servo drive from the Pi | Pi 5 hardware PWM (GPIO18), or PCA9685 over I2C | Hardware PWM first; PCA9685 if the servo jitters |
| D3 | Servo size | SG90 vs MG996R | Test whether an SG90 holds the door open; the servo carries the door's weight in this design |
| D4 | E7 (on-device AI) with Face Recognition on a Pi | Course FAQ #4 says on-device AI may run on the gateway | Plan **with** E7 (it replaces E6 OTA); confirm with the instructor since the E7 text says "MCU" |
| D5 | DHT22 vs DHT11, ENS160 availability | Check the lab inventory | Whatever is in hand by Mon 30 Nov |
| D6 | Dashboard login for remote Open/Close (rule: remote commands need authentication) | Broker username/password per user, a shared dashboard password, or Supabase Auth | See the dashboard review below |

## Rubric targets

- **M1–M8 all required** (each missing = −2). M1 with this design: node = ultrasonic, DHT, LDR, ENS160; gateway = camera, hall effect. 6 types, ENS160 is the spare.
- **E items (pick 5):** E1 FreeRTOS on the node (≥3 tasks: sensor read, link TX/retry, LED/env), E2 ISR on the node (ultrasonic ECHO edge capture with deferred processing via a queue), E4 ACK/retry (done) + SQLite store-and-forward on the Pi, E5 MQTT over TLS + HTTPS device token + no secrets in Git, E7 Face Recognition on the Pi gateway (FAQ #4). Spares: E6 OTA for the node, E8 (own DHT driver at bus level).
- **M5 needs raw sensor data in cloud storage.** MQTT is not storage, and Supabase only stores parking events so far: the Pi must also write readings to the `sensor_readings` table.
- **Scalability (2 of 3 points)** needs 1 physical node + 2 simulated nodes, each identified by the gateway **and the dashboard**. Node ID in the frames alone earns 1 point.
- E1 and E2 no longer fit on the gateway, so the node firmware must move from `loop()` to FreeRTOS tasks.

## Work list

### Gateway on the Pi
- [ ] Flash Raspberry Pi OS (hostname, Wi-Fi, SSH), clone the repo, Python venv, `gateway-pi/` folder
- [ ] Webcam check: `cv2.VideoCapture(0)` at 720p, save a frame
- [ ] Face detection (continuous, low resolution) + recognition (OpenCV YuNet + SFace), enrollment script, match threshold
- [ ] Node link receiver for D1 (same frame format, ACK, dedupe, loss stats; port of `gateway/src/node_link.cpp` from tag `esp32s3-gateway`)
- [ ] Door controller in Python (port of `door_controller.cpp`: Closed / Opening / Open / Closing / Fault, movement timeout, Stop, hall confirmation, no closing while a person is in view)
- [ ] Servo + hall sensor wiring, bench test
- [ ] systemd service with `Restart=always`

### Cloud
- [ ] MQTT broker with TLS + WSS (e.g. HiveMQ Cloud / EMQX Cloud free tier), credentials, topic ACL
- [ ] Pi publishes the MQTT contract (`docs/contract.json`, `docs/mqtt-schema.json`); update the contract for hall-only door feedback
- [ ] Pi posts parking events to the existing `POST /api/parking` (Supabase)
- [ ] Pi uploads raw readings (DHT, LDR, ENS160, distance) to Supabase `sensor_readings` in batches; buffered in SQLite while offline (M5 + E4)
- [ ] SQLite buffer on the Pi + replay on reconnect (E4)
- [ ] LINE Messaging API: unknown face (with photo URL, e.g. Supabase Storage), door fault, door left open, node offline

### Dashboard (see review below)
- [x] Merge the parking page into the main dashboard; one page
- [x] Live data by default; simulator only with `?mode=demo`
- [x] Update to the current design (flap door, hall sensor, Pi, no ESP-WHO/UART text), cut the disclaimer banners
- [x] Fix door feedback for hall-only confirmation (`doorClosed` in telemetry, see `docs/mqtt-schema.json`)
- [x] Stop re-rendering the whole page every 50 ms (1 s clock, CSS door animation)
- [x] Face events, entrance card and visitor photo link (`imageUrl` on events)
- [ ] Per-node view: `nodeId` in telemetry and a small node list on the dashboard (scalability)
- [ ] Login for remote control (D6)
- [ ] Deploy to Vercel

### Sensor Node
- [ ] Transport for D1 in `link.cpp` (UART removed 29 Nov; ESP-NOW is the only transport until then)
- [ ] Laptop script that sends frames as nodes 2 and 3 (scalability demo)
- [ ] Wire DHT, LDR, ENS160, LED; turn on `FEATURE_ENV`
- [ ] FreeRTOS tasks + queues (E1), ECHO ISR with deferred processing (E2)
- [ ] OTA (E6)

### Build, test, report
- [ ] Physical model: base, walls, top-hinged door with the servo at the top, magnet + hall sensor at the closed position, ultrasonic in the bay, webcam at the entrance
- [ ] Test cases + metrics in [test-plan.md](test-plan.md)
- [ ] Report, video, README credits and AI tool declaration; every member has commits (M8)

## Schedule

| Date | Target |
|---|---|
| Sat 28 – Sun 29 Nov | Decide D1–D3. Pi set up, webcam captures a frame, face detection runs. Node link transport started |
| Mon 30 Nov – Tue 1 Dec | Node → Pi link working with ACK. Pi publishes MQTT + parking events. Env sensors on the node. Servo + hall bench test. Dashboard cleanup started |
| Wed 2 – Thu 3 Dec | **Closed loop:** face at the entrance → recognition → servo opens → hall confirms close. Door state machine. Broker with TLS. Dashboard shows live Pi data |
| Fri 4 Dec | LINE alerts with photo. SQLite buffering + replay. Node FreeRTOS + ISR. Dashboard login + Vercel deploy |
| Sat 5 Dec | Physical model assembled, full integration, OTA |
| Sun 6 Dec | Test cases and metric runs (latency, delivery rate, face accuracy, uptime), with repeats |
| Mon 7 Dec | Video, report, README credits / AI declaration, final commits |
| **Tue 8 Dec** | **Demo and submission** |

If the schedule slips, cut in this order: E6 OTA → ENS160 → dashboard polish. Never cut an M item (M5 raw readings included).

## Dashboard review (28 Nov)

Items 1–6 and 8 were fixed on 28 Nov; item 7 (login, D6) is still open.

Size is reasonable (≈2,200 lines of app code, 3 runtime dependencies, 24 tests pass, build OK). The problems are structure and fit with the new design, not package bloat.

| # | Problem | Fix |
|---|---|---|
| 1 | **Two separate apps.** `/` shows only a bare parking page (Supabase); the real dashboard is hidden behind `?view=garage`. Parking history never appears in the main dashboard | One page. Parking card reads `GET /api/parking` (or occupancy from MQTT) inside the main dashboard |
| 2 | **Demo mode is the default.** A full simulator (`demo.js`, mock history, "Demo Lab" buttons) runs unless `?mode=mqtt` is set, so the live demo can show fake data | Live MQTT by default. Keep the simulator only behind `?mode=demo`, or delete it once the Pi publishes data |
| 3 | **Out of date with the design.** Rolling-shutter animation (`translateY`), "Sensor Node → UART", "Face Recognition: ESP-WHO บนบอร์ด", "ไม่มีการปิดประตูอัตโนมัติ", ENS160 as a main panel, a "Stopped" state | Flap-door animation (`rotateX`), hall "closed" indicator, current text, ENS160 as a small metric |
| 4 | **Door feedback won't work with a hall sensor.** `parsePayload` drops `Open`/`Closed` unless `positionConfirmed`, and `CommandTracker` waits for a confirmed `Open`. With hall-only feedback, every Open command will time out as "unknown result" | Treat `Closed` as confirmed by the hall sensor and `Open` as "servo at open angle, unconfirmed"; complete an Open command on the gateway's `completed` ack |
| 5 | **Re-renders the whole page 20×/s.** `useGarage` runs a 50 ms timer that sets `now` and estimates door position even when nothing moves | 1 s clock for freshness; animate the door with a CSS transition instead of a JS timer |
| 6 | **Too many disclaimers.** Several banners and footnotes about simulated data, LOCAL TEST, safety notes, eCO2 caveats | Keep one connection status strip and one alert line |
| 7 | **No way to authenticate remote commands.** The browser connects over WSS with no credentials outside LOCAL TEST, so a real broker either rejects it or accepts anyone | Decide D6. Simplest: a per-user broker login entered on the dashboard (not stored in the bundle), with a topic ACL that only allows that user to publish commands |
| 8 | **Missing features for the current design.** No face recognition events, no unknown-visitor photo, no "door left open" event | Add event types + photo thumbnail in the event log |

The parking backend (`server/parking.js`) is careful but over-engineered for one sensor (microsecond timestamp normalisation, 409 conflicts). It works and is tested, so leave it.
