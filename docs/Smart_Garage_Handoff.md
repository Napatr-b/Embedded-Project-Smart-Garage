# Smart Garage: design handoff

Source of truth for the current design (updated 28 Nov 2026). Where older files disagree (the proposal PDF, the drawio diagram, the ESP32-S3 firmware under git tag `esp32s3-gateway`), this file wins. The work plan and schedule are in [PLAN.md](PLAN.md).

## Goal

A tabletop garage that opens its top-hinged door for an enrolled face, shows whether the bay is occupied, turns on lighting in the dark, logs environmental readings and door/parking events to the cloud, and supports remote status, control and alerts.

## Change history

| Date | Change | Why |
|---|---|---|
| 16 Nov | Repo, dashboard, ESP-IDF gateway, UART link | Initial build |
| 18 Nov | Google Sheets → Supabase (parking events via `POST /api/parking`) | Proper database + dashboard history |
| 18 Nov | UART → ESP-NOW between node and gateway | Breadboard UART wiring kept failing |
| 18 Nov | Ultrasonic moved to the Sensor Node | Bring-up; kept as the design |
| 23 Nov | OV2640 camera test on the ESP32-S3 | Camera did not work |
| 28 Nov | **Gateway: ESP32-S3 → Raspberry Pi 5 + USB webcam** | Camera failure; Face Recognition is much easier in Python/OpenCV (course FAQ #1 allows a Pi gateway) |
| 28 Nov | **Door: sliding panel → top-hinged flap** swung outward by a servo at the top | No rails or crank to build |
| 28 Nov | **IR obstacle sensor → hall effect sensor** (door closed); one ultrasonic only (bay occupancy) | Simpler build; hall gives real door-closed feedback |
| 29 Nov | **ESP-NOW → Wi-Fi UDP** between node and gateway; UART and ESP32-S3 code removed (git tag `esp32s3-gateway`) | The Pi has no ESP-NOW; UDP also makes simulated nodes and OTA easy |

Explain the gateway, link and sensor changes against the proposal in the report.

## Current design

| Part | Design |
|---|---|
| Gateway | **Raspberry Pi 5**, Raspberry Pi OS 64-bit, Python. Receives node frames, runs Face Recognition on the webcam image, drives the door servo, reads the hall effect sensor, publishes MQTT, posts parking events, buffers in SQLite during outages, sends LINE alerts. Runs as a systemd service (`Restart=always`) |
| Camera | USB webcam, 720p, OpenCV `cv2.VideoCapture`. Also the approach trigger: the Pi runs face detection continuously at low resolution and runs recognition once a face stays in view for a few frames |
| Face Recognition | OpenCV YuNet (detection) + SFace (embedding), local enrollment, cosine-similarity threshold. No cloud inference. Liveness detection out of scope |
| Sensor Node | ESP32 DOIT DevKit, PlatformIO + Arduino. **One HC-SR04 ultrasonic** (car in the bay or not), DHT22 (or DHT11), LDR, ENS160 (spare sensor type), LED lighting (on when dark) |
| Node ↔ Gateway link | Same binary frame as before (`shared/protocol/garage_protocol.h`: node ID, SEQ, CRC16, ACK/retry, dedupe) over **Wi-Fi UDP** on the same hotspot; the Pi broadcasts a discovery beacon (`docs/protocol.md`) |
| Gateway sensors | Camera + hall effect sensor with a magnet on the door (door closed) |
| Door | **Top-hinged flap, like a trapdoor.** The servo is mounted at the top of the door frame and swings the door outward to open; no rails. The servo holds the door's weight when open, so keep the panel light (2 mm Plaswood) and test whether an SG90 holds it, else use an MG996R. Servo on **its own 5 V supply**, ground shared with the Pi, never powered from the Pi's 5 V pin |
| Cloud | MQTT over TLS (gateway) and WSS (browser) on one broker, using the existing contract in `docs/contract.json` / `docs/mqtt-schema.json`. Parking events: `POST /api/parking` → Supabase. Dashboard: React/Vite on Vercel. Alerts: LINE Messaging API |

## Main flow

1. The webcam (Pi) detects a face at the entrance.
2. The Pi runs Face Recognition on it (M4 closed loop).
3. Enrolled face → door opens → event logged. Unknown face → door stays closed, LINE alert with photo; the owner can open from the dashboard (authenticated, still subject to local interlocks).
4. The node's ultrasonic detects the car entering or leaving the bay → Pi posts a parking event to Supabase.
5. The door closes after a timeout, but not while the camera still sees someone in the doorway. The hall sensor must confirm "closed" within the movement timeout, otherwise Fault + alert.
6. LDR on the node turns the LED on when it is dark. Environmental readings go to the dashboard.

## Door behaviour and safety (rule 4.3)

- States: Closed, Opening, Open, Closing, Fault.
- Safe stop: movement timeout, Stop command from the dashboard, hall sensor confirmation of "closed", and no closing while the camera sees a person in the doorway.
- Door feedback: the hall sensor confirms only "closed". "Open" is assumed once the servo reaches its open angle; report it as unconfirmed. The dashboard and the MQTT contract must accept this (see the dashboard review in PLAN.md).
- Remote Open/Close needs dashboard authentication and is still checked against the local interlocks.
- Reuse the logic of `gateway/src/door_controller.cpp` and its host tests (git tag `esp32s3-gateway`) when porting to Python.

## Pi 5 notes

- `RPi.GPIO` and `pigpio` do not work on the Pi 5 (RP1 chip). Use `gpiozero` (with `lgpio`) for inputs.
- Servo: hardware PWM on GPIO18 (enable the PWM overlay in `/boot/firmware/config.txt`; confirm the Pi 5 parameters) or a PCA9685 over I2C. Software PWM jitters.
- 3.3 V logic only. Pull the hall sensor output up to 3.3 V, never 5 V.
- Use the official 27 W USB-C supply and the Active Cooler (Face Recognition load). Plan for SD-card corruption on hard power loss.
- Work headless over SSH (VS Code Remote-SSH). Secrets go in a git-ignored `.env` on the Pi.

## Communications

- Every frame and MQTT message carries the node/device ID (scalability) and a sequence number. Gateway ACKs every valid frame, drops duplicates, counts SEQ gaps as loss.
- Scalability demo: a second node ID from another ESP32 or a laptop script sending frames as nodes 2 and 3.
- Gateway timestamps data, buffers readings/events in SQLite while offline and replays on reconnect (E4).
- MQTT topics and payloads: [integration-contract.md](integration-contract.md). Frame format: [protocol.md](protocol.md). Parking API: [parking-mvp.md](parking-mvp.md).

## Rubric summary

- M1 ≥5 sensor types (≥2 node, ≥2 gateway) · M2 actuator (servo) · M3 node → gateway link · M4 AI in a closed loop (face → door) · M5 cloud storage + dashboard · M6 notifications (LINE) · M7 safety · M8 public Git with commits from every member. Each missing item is −2.
- M1 count: node = ultrasonic, DHT, LDR, ENS160; gateway = camera, hall effect → 6 types (ENS160 is the spare).
- Planned E items: E1 (node FreeRTOS), E2 (node ISR), E4 (ACK/retry + SQLite buffering), E5 (TLS + auth + no secrets), E7 (Face Recognition on the Pi gateway; course FAQ #4 allows the gateway, confirm with the instructor). Spares: E6 (node OTA), E8.
- M5: raw sensor readings must be stored in Supabase (`sensor_readings`), not only parking events.
- Metrics (repeated, mean + min/max): end-to-end latency, node → gateway delivery rate, face recognition accuracy, uptime.

## Existing files

- `docs/Smart_Garage_Proposal_TH.pdf`: submitted proposal (predates Supabase, ESP-NOW and the Pi).
- ESP32-S3 gateway firmware and OV2640 test: removed 29 Nov 2026, kept under git tag `esp32s3-gateway`.
- Smart_Garage_Architecture.drawio and Smart_Garage.blend (outside the repo): update the gateway block to the Pi 5.
