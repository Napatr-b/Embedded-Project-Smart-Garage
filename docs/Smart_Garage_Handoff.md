# Smart Garage: design handoff

Source of truth for the current design (updated 28 Nov 2026). Where older files disagree (the proposal PDF, the drawio diagram, `wiring.md`, `framework-decision.md`, the ESP32-S3 `gateway/` firmware), this file wins. The work plan and schedule are in [PLAN.md](PLAN.md).

## Goal

A tabletop garage that opens a sliding door for an enrolled face, shows whether the bay is occupied, turns on lighting in the dark, logs environmental readings and door/parking events to the cloud, and supports remote status, control and alerts.

## Change history

| Date | Change | Why |
|---|---|---|
| 16 Nov | Repo, dashboard, ESP-IDF gateway, UART link | Initial build |
| 18 Nov | Google Sheets → Supabase (parking events via `POST /api/parking`) | Proper database + dashboard history |
| 18 Nov | UART → ESP-NOW between node and gateway | Breadboard UART wiring kept failing |
| 18 Nov | Ultrasonic moved to the Sensor Node | Bring-up; kept as the design |
| 23 Nov | OV2640 camera test on the ESP32-S3 | Camera did not work |
| 28 Nov | **Gateway: ESP32-S3 → Raspberry Pi 5 + USB webcam** | Camera failure; Face Recognition is much easier in Python/OpenCV (course FAQ #1 allows a Pi gateway) |

Explain the gateway, link and sensor changes against the proposal in the report.

## Current design

| Part | Design |
|---|---|
| Gateway | **Raspberry Pi 5**, Raspberry Pi OS 64-bit, Python. Receives node frames, runs Face Recognition on the webcam image, drives the door servo, reads the IR obstacle sensor, publishes MQTT, posts parking events, buffers in SQLite during outages, sends LINE alerts. Runs as a systemd service (`Restart=always`) |
| Camera | USB webcam, 720p, OpenCV `cv2.VideoCapture` |
| Face Recognition | OpenCV YuNet (detection) + SFace (embedding), local enrollment, cosine-similarity threshold. No cloud inference. Liveness detection out of scope |
| Sensor Node | ESP32 DOIT DevKit, PlatformIO + Arduino. **Two HC-SR04 ultrasonics** (entrance approach, bay occupancy), DHT22 (or DHT11), LDR, ENS160 (spare sensor type), LED lighting (on when dark) |
| Node ↔ Gateway link | Same binary frame as before (`shared/protocol/garage_protocol.h`: node ID, SEQ, CRC16, ACK/retry, dedupe). **Transport to the Pi is decision D1 in PLAN.md** (recommended: Wi-Fi UDP) |
| Gateway sensors | Camera + IR obstacle sensor (door path / closing interlock). Optional limit/hall switch for door-closed feedback |
| Door | Sliding panel in guides, 180° positional servo with crank + rod (SG90 first, MG996R if needed), 2 mm Plaswood. Servo on **its own 5 V supply**, ground shared with the Pi, never powered from the Pi's 5 V pin |
| Cloud | MQTT over TLS (gateway) and WSS (browser) on one broker, using the existing contract in `docs/contract.json` / `docs/mqtt-schema.json`. Parking events: `POST /api/parking` → Supabase. Dashboard: React/Vite on Vercel. Alerts: LINE Messaging API |

## Main flow

1. Entrance ultrasonic (node) reports someone/a car approaching.
2. Pi captures a webcam frame and runs Face Recognition (M4 closed loop).
3. Enrolled face → door opens → event logged. Unknown face → door stays closed, LINE alert with photo; the owner can open from the dashboard (authenticated, still subject to local interlocks).
4. Bay ultrasonic (node) detects occupancy change → Pi posts a parking event to Supabase.
5. Door closes after a timeout only if the IR sensor shows the path is clear. No confirmation within the movement timeout → Fault + alert.
6. LDR on the node turns the LED on when it is dark. Environmental readings go to the dashboard.

## Door behaviour and safety (rule 4.3)

- States: Closed, Opening, Open, Closing, Fault.
- Safe stop: movement timeout, Stop command from the dashboard, IR obstruction interlock while closing.
- Remote Open/Close needs dashboard authentication and is still checked against the local interlocks.
- Reuse the logic of `gateway/src/door_controller.cpp` and its host tests when porting to Python.

## Pi 5 notes

- `RPi.GPIO` and `pigpio` do not work on the Pi 5 (RP1 chip). Use `gpiozero` (with `lgpio`) for inputs.
- Servo: hardware PWM on GPIO18 (enable the PWM overlay in `/boot/firmware/config.txt`; confirm the Pi 5 parameters) or a PCA9685 over I2C. Software PWM jitters.
- 3.3 V logic only. Power the IR obstacle module at 3.3 V so its output is safe for the Pi.
- Use the official 27 W USB-C supply and the Active Cooler (Face Recognition load). Plan for SD-card corruption on hard power loss.
- Work headless over SSH (VS Code Remote-SSH). Secrets go in a git-ignored `.env` on the Pi.

## Communications

- Every frame and MQTT message carries the node/device ID (scalability) and a sequence number. Gateway ACKs every valid frame, drops duplicates, counts SEQ gaps as loss.
- Scalability demo: a second node ID from another ESP32 or a laptop script sending frames as nodes 2 and 3.
- Gateway timestamps data, buffers readings/events in SQLite while offline and replays on reconnect (E4).
- MQTT topics and payloads: [integration-contract.md](integration-contract.md). Frame format: [protocol.md](protocol.md). Parking API: [parking-mvp.md](parking-mvp.md).

## Rubric summary

- M1 ≥5 sensor types (≥2 node, ≥2 gateway) · M2 actuator (servo) · M3 node → gateway link · M4 AI in a closed loop (face → door) · M5 cloud storage + dashboard · M6 notifications (LINE) · M7 safety · M8 public Git with commits from every member. Each missing item is −2.
- Planned E items: E1 (node FreeRTOS), E2 (node ISR), E4 (ACK/retry + SQLite buffering), E5 (TLS + auth + no secrets), E6 (node OTA). Spare: E8. E7 only if the instructor accepts Face Recognition on a Pi.
- Metrics (repeated, mean + min/max): end-to-end latency, node → gateway delivery rate, face recognition accuracy, uptime.

## Existing files

- `docs/Smart_Garage_Proposal_TH.pdf`: submitted proposal (predates Supabase, ESP-NOW and the Pi).
- `gateway/`, `camera-test/`: ESP32-S3 firmware and OV2640 test, kept as reference until the Pi gateway replaces them.
- Smart_Garage_Architecture.drawio and Smart_Garage.blend (outside the repo): update the gateway block to the Pi 5.
