# Smart Garage — CEDT Embedded Systems Final Project 2026

Team project (Patr, Thanamas, bomxcopy). Miniature tabletop smart garage: a top-hinged door swings open for an enrolled face, the system shows whether the bay is occupied, turns on lighting in the dark, logs readings and events to the cloud, and supports remote status, control and alerts.

**Read first:** `docs/Smart_Garage_Handoff.md` (current design, source of truth) and `docs/PLAN.md` (remaining work, open decisions, schedule). Where older files disagree with the handoff, the handoff wins.

## Conventions

- Docs and comments may be in Thai or English. Keep technical terms (Gateway, Face Recognition, FreeRTOS, MQTT…) in English.
- Every member must be able to explain their own code in Q&A, so explain non-obvious design choices briefly in comments.
- Cite code from other people or projects in the README and report. AI tool use is declared in the report.
- Keep commits attributable to the member who did the work (M8 + peer factor).

## Hardware (current design)

| Part | Board / parts |
|---|---|
| Gateway | Raspberry Pi 5, Python. USB webcam (Face Recognition), hall effect sensor (door closed), door servo, Wi-Fi → cloud |
| Sensor Node | ESP32 DOIT DevKit, PlatformIO + Arduino. 1× HC-SR04 (car in the bay or not), DHT22/DHT11, LDR, ENS160, LED |
| Link | Shared frame format in `shared/protocol/garage_protocol.h`, over Wi-Fi UDP with a discovery beacon (`docs/protocol.md`) |
| Door | Top-hinged flap (like a trapdoor): a servo mounted at the top swings the door outward to open. No rails. Servo on its own 5 V supply with shared ground |

The previous ESP32-S3 gateway (`gateway/`, `camera-test/`) was removed on 29 Nov 2026. It is kept under the git tag `esp32s3-gateway` as a reference for porting (door state machine, command guard, node link receiver): `git show esp32s3-gateway:gateway/src/door_controller.cpp`.

## Rules that must hold

- **Never commit secrets** (Wi-Fi passwords, API keys, MQTT credentials, LINE tokens, device tokens, Supabase secret keys). Use git-ignored files (`.env`, `config.local.h`) and commit `*.example` templates. This is also rubric E5.
- Every frame/MQTT message carries a node or device ID and a sequence number. Frames have a CRC with ACK/retry (E4).
- Moving parts need a safe stop: movement timeout + Stop command + hall sensor confirmation + a check that nobody is in the doorway before closing. Door states: Closed, Opening, Open, Closing, Fault. Dashboard commands still pass local interlocks.
- The gateway buffers readings and events while the cloud is unreachable and replays them on reconnect (E4).
- Treat every integration as unverified until it has been demonstrated on hardware; record results in `docs/test-plan.md`.

## Deadlines

- Tue 8 Dec 2026: final demo, report (≤10 pages), video, source + repo link.

## Repo layout

```
sensor-node/    ESP32 DOIT node (PlatformIO + Arduino): link, ultrasonic, env_sensors
shared/protocol garage_protocol.h: frame, CRC16, parser, UDP ports; test-vectors.json for the Python side
supabase/       PostgreSQL migrations
dashboard/      React + Vite web app + parking API (Vercel)
cloud/          MQTT / LINE notes
gateway-pi/     Raspberry Pi gateway (Python): node_link.py, garage_protocol.py, tests/
tools/          fake_node.py (simulated nodes), local MQTT test broker, contract sync
docs/           handoff, plan, protocol, pin map, test plan, proposal
```

