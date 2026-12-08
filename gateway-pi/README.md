# Raspberry Pi 5 gateway

Python: standard library, plus OpenCV (`python3-opencv`) for the camera parts. Runs on the Pi (Raspberry Pi OS 64-bit) and, for testing, on any laptop.

| File | What it does |
|---|---|
| `garage_protocol.py` | Node frame format (same bytes as `shared/protocol/garage_protocol.h`), payload decoding, discovery beacon |
| `node_link.py` | Receives node frames over Wi-Fi UDP, ACKs, drops duplicates, counts loss, tracks online/offline, broadcasts the discovery beacon |
| `gateway.py` | The gateway app: node link, parking, Face Recognition with snapshots, MQTT and the door, each on its own thread |
| `door.py` | Door state machine (Closed / Opening / Open / Closing / Stopped / Fault), slow servo ramp, hall shut-tight report, optional camera doorway check, auto-close; servo and hall drivers |
| `parking.py` | Bay occupancy from the ultrasonic (hysteresis) → parking events → `POST /api/parking` |
| `vision.py` | Webcam thread + YuNet/SFace recognition + `VisitDecider` (3 of 5 frames, one decision per visit) + `DoorwayWatch` (movement or a face = doorway busy) |
| `snapshots.py` | One JPEG per visit with the face box → `POST /api/snapshot` → Supabase Storage, returns a signed `imageUrl` |
| `outbox.py` | SQLite store-and-forward + background uploader with retry (E4), shared by parking and snapshots |
| `mqtt_link.py` | MQTT over TLS to the broker: status (+ Last Will), telemetry snapshot every 3 s, events, and commands checked by `CommandGuard` with acks |
| `contract_generated.py` | Topic prefix and timings from `docs/contract.json` (made by `node tools/sync-contract.mjs`, do not edit) |
| `cloud_api.py` | `.env` settings and HTTPS calls to the Vercel API with the device token |
| `enrollment.py`, `enroll.py`, `*_check.py` | Guided face enrollment (ready → straight → left → right, spoken by the dashboard), its command-line version, and bench checks for the camera, detection and recognition (docs/test-plan.md) |
| `.env.example` | Settings template. Copy to `.env` on the Pi (git-ignored) |
| `tests/` | pytest: frames checked against `shared/protocol/test-vectors.json` (made by the C code), tracker logic, end-to-end UDP with simulated loss |

## Test without the sensor node board

Two terminals from the repo root, on the same machine or the same Wi-Fi:

```
python gateway-pi/node_link.py
python tools/fake_node.py                 # simulated nodes 2 and 3, finds the gateway from its beacon
python tools/fake_node.py --drop 0.2      # 20 % of sends lost: watch the retries recover them (E4)
```

The gateway prints each frame, `ONLINE` / `OFFLINE` per node and a `delivery=` line every 10 s (the packet delivery metric for the report).

On Windows, allow Python through the firewall when asked (private networks), or incoming UDP is blocked. On Windows use `python`; on the Pi use `python3`.

## With the real node

1. Node: copy `sensor-node/include/secrets.example.h` to `secrets.h` and set the hotspot name and password (2.4 GHz; on iPhone turn on "Maximize Compatibility"). Build and upload.
2. Pi (or laptop) on the same hotspot: `python3 gateway-pi/node_link.py`.
3. The node prints `[link] gateway found at ...` and its LED blinks once per ACKed frame.
4. Scalability demo: real node 1 plus `python3 tools/fake_node.py` (nodes 2 and 3) at the same time.

If the node never finds the gateway, the hotspot may block broadcasts. Use `--beacon-to <subnet broadcast>` (e.g. `172.20.10.15` on an iPhone hotspot), or set `GATEWAY_IP` in the node's `secrets.h`.

## Bay sensor on the Pi (optional)

If the sensor node's board cannot give the HC-SR04 a real 5 V (the YD ESP32-S3's "5V" pin gives ~1.8 V unless its IN-OUT pad is soldered), wire the HC-SR04 to the Pi instead and set `ULTRASONIC_SOURCE=pi` in `.env`: VCC → pin 2 (5V), GND → pin 6, TRIG → GPIO23 (pin 16), ECHO → 10k → GPIO24 (pin 18) with 20k (two 10k in series) from GPIO24 to GND. The divider is required: ECHO is 5 V, the Pi's GPIO is 3.3 V. `ultrasonic.py` times both ECHO edges with kernel timestamps (lgpio alerts), so no busy polling and no Python timing jitter. Bench test with the gateway stopped: `python3 gateway-pi/ultrasonic.py`. Set `FEATURE_ULTRASONIC 0` in the node's `config.h` so the node stops sending its own (empty) readings.

## Cloud: environment history

The gateway averages the node's DHT and LDR readings over `READINGS_EVERY_S` (120 s) and sends one row to `POST /api/readings` (same device token as parking), which stores it in the Supabase table `sensor_readings` (rubric M5). Rows wait in the SQLite outbox while offline (E4). The dashboard's chart loads the last 1 / 6 / 24 hours from `GET /api/readings` as 5-minute averages, and live MQTT values fill in the minutes since. Test one row: `python3 gateway-pi/readings.py --test` (expect `HTTP 201`). Set `LDR_DARK_IS_HIGH` in `.env` to the same value as in `sensor-node/include/config.h`, so the dashboard shows light the right way round as a percentage.

## Cloud: parking events and face snapshots

The Pi never holds the Supabase secret key. It calls the dashboard API on Vercel with a device token, and the API writes to Supabase ([Cloud setup](../README.md#cloud-setup)).

| Pi sends | API | Stored in Supabase |
|---|---|---|
| Bay OCCUPIED / VACANT | `POST /api/parking` (JSON) | `garage_events` (`OCCUPANCY_CHANGED`) |
| One photo per face visit | `POST /api/snapshot` (raw JPEG, metadata in `X-*` headers) | private `snapshots` bucket + `garage_events` (`FACE_RECOGNIZED` / `FACE_UNKNOWN`, `image_path`, `face_name`, `face_score`). The reply has a signed `imageUrl` (7 days) |

Setup, once:

1. Supabase (whoever has access): run `supabase/migrations/20261130000000_face_snapshots.sql` in the SQL Editor. It adds the face columns and the private `snapshots` bucket.
2. Vercel: redeploy so `api/snapshot.js` goes live. It uses the same `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `PARKING_GATEWAY_ID` and `PARKING_DEVICE_TOKEN` as `/api/parking`; nothing new to set.
3. Pi: `cp gateway-pi/.env.example gateway-pi/.env`, set `API_BASE_URL` (`https://<app>.vercel.app`) and `API_DEVICE_TOKEN` (same value as `PARKING_DEVICE_TOKEN` on Vercel).

Check each part on its own, then run everything:

```
python3 gateway-pi/parking.py --test occupied            # expect: result: sent, HTTP 201
python3 gateway-pi/snapshots.py --test gateway-pi/test_face.jpg   # expect: HTTP 201 and an imageUrl
python3 gateway-pi/gateway.py                            # node link + parking + camera
python3 gateway-pi/gateway.py --no-camera                # without the webcam
```

With the camera on, a face that stays in view gives one log line per visit (`face at the entrance: patr` or `UNKNOWN`) and one uploaded snapshot. The next snapshot for the same person needs them to leave the view for 3 s.

Offline test (E4): turn off mobile data on the hotspot, make a visit and change the bay state, turn data back on. Items wait in `gateway-pi/data/outbox.db` and are sent oldest first.

Parking thresholds default to 60 / 80 cm. Measure the distance with the car in and out of the model's bay and set `PARKING_OCCUPIED_MM` / `PARKING_VACANT_MM` in `.env`.

Privacy: photos are people's faces. The bucket is private, links expire after 7 days, and `gateway-pi/faces/`, `gateway-pi/data/` and test photos are git-ignored. Delete old photos from the bucket after the project.

## MQTT (live dashboard and commands)

Broker: HiveMQ Cloud (free Serverless). The Pi connects with MQTT over TLS on port 8883; the dashboard uses WebSocket over TLS on port 8884, path `/mqtt`. Topics and payloads follow [integration-contract.md](../docs/integration-contract.md): `draft/smart-garage/<deviceId>/{telemetry,status,command,ack,event}`.

1. HiveMQ Cloud → Access Management: one login for the Pi (`garage-gateway`) and one per dashboard user (e.g. `garage-web`).
2. Pi: `sudo apt install -y python3-paho-mqtt`, then set `MQTT_HOST` (host only), `MQTT_USERNAME`, `MQTT_PASSWORD` in `gateway-pi/.env`.
3. Vercel: set `VITE_MQTT_URL=wss://<host>:8884/mqtt` and `VITE_DEVICE_ID=garage-01`, then redeploy. No password goes into Vercel: each user types their own login on the dashboard (kept only for that browser tab).
4. `python3 gateway-pi/gateway.py`, open the dashboard, log in. The gateway badge turns online, telemetry updates every 3 s, face visits appear with their photo.

What the gateway publishes: `status` (retained, online:true every 3 s; the broker publishes the Last Will online:false if the Pi drops), `telemetry` (distance, occupancy, environment from node 1; anything older than 15 s is sent as null), `event` (`FACE_MATCHED` / `FACE_UNKNOWN` with `imageUrl` once the photo is stored, `OCCUPANCY_CHANGED`).

Commands: each one gets `received`, then `rejected` with a reason, until the door controller is added (`actuator_disabled_no_wiring_or_feedback`). Retained, stale (older than 8 s), future, duplicate, replayed and wrong-device commands are always rejected.

## Door (servo + hall sensor)

Wiring ([pin-map.md](../docs/pin-map.md)): servo signal → GPIO18 (pin 12), servo power from its **own 5 V supply**, servo GND **and** supply GND to a Pi GND pin. Hall sensor output → GPIO17 (pin 11), the Pi's internal pull-up keeps it at 3.3 V; never pull it up to 5 V.

1. Hardware PWM (no jitter): add `dtoverlay=pwm,pin=18,func=2` to `/boot/firmware/config.txt` and reboot. Without it, use `DOOR_SERVO_DRIVER=gpiozero`.
2. In `.env`: `DOOR_SERVO_DRIVER=hardware`, then find the angles: start with `DOOR_CLOSED_ANGLE=0`, `DOOR_OPEN_ANGLE=90` and adjust until the flap hangs closed at one and is fully open at the other.
3. `python3 gateway-pi/gateway.py`: at start the door "homes" (servo to the closed angle) and the log shows `door: Closed, hall True`. If it says `hall False` (or logs `DOOR_NOT_SHUT`) with the door shut, the magnet is too far from the sensor or the output is not low with the magnet near.

How it behaves:
- An enrolled face opens it (one decision per visit). The dashboard's Open/Close toggle and Stop send commands; each gets `received`, `accepted`, then `completed` (or `rejected` with a reason).
- The servo moves over `DOOR_TRAVEL_S` (slow on purpose). Closed is reported when the servo reaches the closed angle; the hall sensor only reports whether the flap is shut tight (`DOOR_NOT_SHUT` event if not), it never stops or faults the door. A movement that does not finish within the movement timeout = **Fault**.
- People in front of the camera never stop the door (`DOOR_INTERLOCK=off`, the default): the camera watches the approach, not the swing of the flap. The door's safety is the slow ramp, the movement timeout, Stop on the dashboard and the hall sensor's shut-tight report. `DOOR_INTERLOCK=faces` (or `motion`) turns the old camera check back on: automatic closing then waits, and reverses, while a face (or any movement) is in view.
- The dashboard's Close is the operator's decision: the camera does not hold it back (the camera watches the approach, not the swing of the flap). `DOOR_REMOTE_CAMERA_CHECK=1` applies the doorway check to it too. Stop always works.
- The dashboard's Open holds the door for `DOOR_REMOTE_HOLD_S` (5 min), until Close, or until the bay ultrasonic sees a car park or leave (then it closes after `DOOR_CLOSE_AFTER_CAR_S`; `DOOR_HOLD_UNTIL_CAR=off` ignores the car, `always` also waits for a car after a face open). The page shows the countdown; Open again (or "ต่อเวลา 5 นาที") restarts it. Stop while open cancels the automatic close.
- A face that is not recognised straight away is only reported as unknown after `VISION_UNKNOWN_AFTER_S` (3 s) of continuous unmatched presence, and any known match in that visit suppresses the unknown decision. If the same visit is recognised later, the door opens and the dashboard replaces the "unknown visitor" entry.
- The servo signal is off while the door rests closed (no jitter); with hardware PWM (overlay) it is steady while open too.
- Manual servo test without the gateway or any rule: stop `gateway.py`, then `python3 gateway-pi/bench/servo_test.py` (type an angle, `open`, `close`, `sweep`). It prints whether the Pi is really sending the signal, which separates software problems from wiring/power problems.
- Stopping the gateway (Ctrl + C) or a crash turns the servo off and gravity closes the flap: keep hands clear.

Without wiring, `DOOR_SERVO_DRIVER=sim` runs a pretend door so the dashboard buttons can be tried (data is marked simulated).

## Tests

```
pip install pytest
python -m pytest gateway-pi/tests
```

After changing `shared/protocol/garage_protocol.h`, regenerate the vectors (command at the top of `shared/protocol/make_test_vectors.c`).

## Start automatically at boot

`smart-garage.service` runs `gateway.py` at boot and restarts it 5 s after any crash, so the system recovers by itself after a power cut or reboot (Robustness). Stop any `gateway.py` you started by hand first, then:

```bash
cd ~/Embedded-Project-Smart-Garage
sudo cp gateway-pi/smart-garage.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now smart-garage
```

- Live log: `journalctl -u smart-garage -f` (Ctrl+C only stops watching)
- Restart after `git pull` or a `.env` change: `sudo systemctl restart smart-garage`
- Stop it to run a bench test (`gateway-pi/bench/`), `ultrasonic.py` or `enroll.py`: `sudo systemctl stop smart-garage` (start again with `start`)
- Turn off auto start: `sudo systemctl disable --now smart-garage`
- Different user, folder or a venv: edit `User`, `WorkingDirectory` and `ExecStart` in the file, copy it again, `daemon-reload`.
