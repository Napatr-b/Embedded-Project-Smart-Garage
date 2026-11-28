# Smart Garage: plan to the final demo

Updated 28 Nov 2026. Final demo, report (≤10 pages), video and repo link are due **Tue 8 Dec 2026**.
The current design is in [Smart_Garage_Handoff.md](Smart_Garage_Handoff.md). This file covers what is left, in what order, and who does it.

## Where we are (28 Nov)

| Area | Status |
|---|---|
| Checkpoint video (20 Nov) | Submitted |
| Node → ESP32-S3 gateway over ESP-NOW | **Verified on the bench** (18 Nov): 22/22 + 21/21 frames ACKed first try, 100 % delivery. One short run only |
| Frame protocol (node ID, SEQ, CRC16, ACK/retry, dedupe) | Written, used on both boards. Kept for the Pi |
| Dashboard (React/Vite), MQTT contract, Supabase parking API | Built, unit-tested, parking API tested in mock mode. Not deployed |
| ESP32-S3 gateway firmware (ESP-IDF) | Builds; door state machine and command guard tested on the host. **Being replaced by the Pi** |
| OV2640 camera on the ESP32-S3 | **Did not work.** No progress since 23 Nov. Replaced by Pi 5 + USB webcam |
| Node environment sensors (DHT22, LDR, ENS160), LED | Code stubs only, not wired (`FEATURE_ENV 0`) |
| Servo, door mechanism, IR, Face Recognition, LINE, MQTT broker, Vercel deploy | Not started / not tested |

## Decisions made on 28 Nov

1. **Gateway = Raspberry Pi 5 + USB webcam.** Python on Raspberry Pi OS (64-bit). The ESP32-S3 firmware in `gateway/` and `camera-test/` stays in the repo as a reference (door state machine, command guard, MQTT contract) until the Pi version replaces it.
2. **Ultrasonic sensors live on the Sensor Node** (as the code already does): one at the entrance (approach → trigger face capture) and one in the bay (occupancy → parking events).
3. Team: Patr, Thanamas (Thanamas09), bomxcopy.

## Decisions still needed (blocking)

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | Node ↔ Pi link (the Pi has no ESP-NOW) | **A. Wi-Fi UDP**: node and Pi on the same hotspot, same frames + ACK over UDP. **B. ESP32-S3 as a radio bridge**: keeps the verified ESP-NOW link, S3 forwards frames to the Pi over USB serial. **C. Wired UART** to the Pi | **A**: one less board, small change in `link.cpp`, and Wi-Fi on the node also makes OTA (E6) easy. B is the fallback if the hotspot is unreliable |
| D2 | Second sensor type on the gateway (M1 needs ≥2 on the gateway; the camera is one) | IR obstacle sensor (door path / closing safety), hall/limit switch (door closed feedback) | **IR obstacle** for M1 + safety. Add a limit switch for door feedback if time allows |
| D3 | Servo drive from the Pi | Pi 5 hardware PWM (GPIO18), or PCA9685 over I2C | Hardware PWM first; PCA9685 if the servo jitters |
| D4 | E7 (on-device AI) with Face Recognition on a Pi | Ask the instructor | Plan without E7; add it only if approved |
| D5 | DHT22 vs DHT11, ENS160 availability | Check the lab inventory | Whatever is actually in hand by Mon 30 Nov |

## Rubric targets

- **M1–M8 all required** (each missing = −2). M1 count with this design: node = ultrasonic, DHT, LDR (+ ENS160); gateway = camera, IR obstacle. That is 5 types with ENS160 as the spare, so keep a spare DHT.
- **E items (pick 5):** E1 FreeRTOS on the node (≥3 tasks: sensor read, link TX/retry, LED/env), E2 ISR on the node (ultrasonic ECHO edge capture with deferred processing via a queue), E4 ACK/retry (done) + SQLite store-and-forward on the Pi, E5 MQTT over TLS + HTTPS device token + no secrets in Git, E6 OTA for the node. Spare: E8 (own DHT driver at bus level). E7 only if D4 is approved.
- E1 and E2 no longer fit on the gateway, so the node firmware must move from `loop()` to FreeRTOS tasks.

## Work breakdown

Owners are a proposal; swap freely, but every member needs their own commits (M8).

### Gateway on the Pi (proposed owner: Patr)
- [ ] Flash Raspberry Pi OS (hostname, Wi-Fi, SSH), clone the repo, Python venv, `gateway-pi/` folder
- [ ] Webcam check: `cv2.VideoCapture(0)` at 720p, save a frame
- [ ] Face detection + recognition (OpenCV YuNet + SFace), enrollment script, match threshold
- [ ] Node link receiver for D1 (same frame format, ACK, dedupe, loss stats; port of `gateway/src/node_link.cpp`)
- [ ] Door controller in Python (port of `door_controller.cpp`: Closed / Opening / Open / Closing / Fault, movement timeout, Stop, IR interlock)
- [ ] Servo + IR wiring, bench test
- [ ] systemd service with `Restart=always`

### Cloud and dashboard (proposed owner: Thanamas)
- [ ] MQTT broker with TLS + WSS (e.g. HiveMQ Cloud / EMQX Cloud free tier), credentials, topic ACL
- [ ] Pi publishes the **existing** MQTT contract (`docs/contract.json`, `docs/mqtt-schema.json`) so the dashboard needs no changes
- [ ] Pi posts parking events to the existing `POST /api/parking` (Supabase)
- [ ] SQLite buffer on the Pi + replay on reconnect (E4)
- [ ] LINE Messaging API: unknown face (with photo URL, e.g. Supabase Storage), door fault, node offline
- [ ] Deploy the dashboard to Vercel

### Sensor Node (proposed owner: bomxcopy)
- [ ] Second ultrasonic (entrance) + sensor ID in the ULTRASONIC payload; entrance sampled faster (~250 ms)
- [ ] Transport for D1 in `link.cpp`
- [ ] Wire DHT, LDR, ENS160, LED; turn on `FEATURE_ENV`
- [ ] FreeRTOS tasks + queues (E1), ECHO ISR with deferred processing (E2)
- [ ] OTA (E6)

### Everyone
- [ ] Build the physical model (base, sliding door, servo linkage, sensor mounts)
- [ ] Test cases + metrics in [test-plan.md](test-plan.md)
- [ ] Report, video, README credits and AI tool declaration

## Schedule

| Date | Target |
|---|---|
| Sat 28 – Sun 29 Nov | Decide D1–D3. Pi set up, webcam captures a frame, face detection runs. Node link transport started |
| Mon 30 Nov – Tue 1 Dec | Node → Pi link working with ACK. Pi publishes MQTT + parking events; dashboard shows live data. Second ultrasonic + env sensors on the node. Servo bench test |
| Wed 2 – Thu 3 Dec | **Closed loop:** entrance ultrasonic → face recognition → servo opens. Door state machine + IR interlock. Broker with TLS |
| Fri 4 Dec | LINE alerts with photo. SQLite buffering + replay. Node FreeRTOS + ISR |
| Sat 5 Dec | Physical model assembled, full integration, OTA |
| Sun 6 Dec | Test cases and metric runs (latency, delivery rate, face accuracy, uptime), with repeats |
| Mon 7 Dec | Video, report, README credits / AI declaration, final commits |
| **Tue 8 Dec** | **Demo and submission** |

If the schedule slips, cut in this order: E6 OTA → ENS160 → limit switch → dashboard polish. Never cut an M item.
