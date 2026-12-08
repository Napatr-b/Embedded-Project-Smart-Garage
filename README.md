# Smart Garage: CEDT Embedded Systems Final Project 2026

Miniature smart garage. A top-hinged door swings open for an enrolled face (Face Recognition on a Raspberry Pi 5
gateway with a USB webcam), the bay shows whether a car is parked, a light turns on in the dark, readings and events
are logged to the cloud, and a web dashboard gives remote status, control and face enrollment. Unknown faces raise a
Discord alert.

```
 Sensor node (ESP32-S3)          Gateway (Raspberry Pi 5)                 Cloud                      Users
 DHT11, LDR, RGB LED     --Wi-Fi UDP, CRC + ACK-->  webcam + Face Recognition    --MQTT/TLS-->   EMQX broker  <--WSS--  Dashboard (Vercel)
 FreeRTOS: 3 tasks, 2 ISRs                          door servo + hall sensor     --HTTPS--->     Vercel API -> Supabase
                                                    HC-SR04 bay sensor           --webhook->     Discord alerts + bot
                                                    SQLite outbox (offline buffer)
```

## Repository

```
sensor-node/    ESP32-S3 firmware (PlatformIO + Arduino, FreeRTOS): DHT11, LDR, RGB light, link to the Pi
gateway-pi/     Raspberry Pi 5 gateway (Python): door, camera + Face Recognition, node link, MQTT, cloud upload
  bench/        One-part hardware checks (webcam, face detection, recognition, servo)
  tests/        Unit tests (pytest)
shared/protocol Node <-> gateway frame format (C header + Python twin), CRC16, test vectors
dashboard/      React + Vite web dashboard and API routes (Vercel)
supabase/       PostgreSQL migrations
tools/          fake_node.py (simulated nodes), local MQTT broker, contract sync
docs/           Proposal, pin map, frame protocol, MQTT contract, test plan, demo script
```

## Getting started

- **Sensor node:** open `sensor-node/` in VS Code + PlatformIO, copy `include/secrets.example.h` to `include/secrets.h`
  (hotspot name and password), then Upload. Details: [sensor-node/](sensor-node/), wiring: [docs/pin-map.md](docs/pin-map.md).
- **Gateway:** [gateway-pi/README.md](gateway-pi/README.md) (setup, `.env`, enrollment, auto start at boot).
  Hardware checks: [gateway-pi/bench/](gateway-pi/bench/).
- **Dashboard:** [dashboard/README.md](dashboard/README.md).

## Cloud setup

1. **Supabase:** create a project and run both files in [supabase/migrations](supabase/migrations) in the SQL Editor
   (tables `garage_events`, `sensor_readings`, `door_commands`, face snapshots; RLS on).
2. **Vercel:** import the repo with Root Directory `dashboard` (Vite preset) and set the server-side variables from
   `dashboard/.env.example`: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `PARKING_GATEWAY_ID`, `PARKING_DEVICE_TOKEN`.
   Never put a secret in a `VITE_*` variable: those are sent to the browser.
3. **Gateway:** in `gateway-pi/.env` set the API URL and the same device token, plus the MQTT broker login.
   The Pi never holds the Supabase key; it calls the Vercel API, which writes to Supabase.
4. **MQTT:** EMQX Cloud over TLS (port 8883 for the Pi, WSS for the dashboard). Topics and payloads:
   [docs/integration-contract.md](docs/integration-contract.md).

Secrets live only in git-ignored files (`.env`, `secrets.h`) and Vercel settings; the repo has `*.example` templates.

## Tests

```
python -m pytest gateway-pi/tests        # gateway
cd dashboard && npm test                 # dashboard
```

Test cases and results: [docs/test-plan.md](docs/test-plan.md).

## Team

| Member | GitHub |
|---|---|
| Patr | Napatr-b |
| Thanamas | Thanamas09 |
| bomxcopy | bomxcopy |

## Credits and AI tool declaration

- Face models: YuNet (face detection) and SFace (face recognition) from the OpenCV Zoo, run with OpenCV.
- Libraries: Adafruit DHT sensor library, paho-mqtt, gpiozero / lgpio, discord.py, React, Vite, MQTT.js.
- AI tools: Claude (Anthropic) helped write and debug parts of the gateway, dashboard and sensor-node code and
  the wiring checks. Every part was tested on the hardware, and the member responsible can explain it.
  Details per member are in the report.
