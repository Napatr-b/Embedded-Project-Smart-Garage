# Smart Garage: tech debt review

Review date: 28 Nov 2026, at commit `ce676c7`.

## Overall

The repo is in good shape for its size (about 5k lines of code). The dashboard's 26 tests all pass, `npm audit` reports 0 vulnerabilities, and no secrets are committed (`.gitignore` plus `*.example` templates are set up correctly). Most of the debt comes from the design pivot (ESP32-S3 gateway → Raspberry Pi 5), not from poor code.

## Prioritised list

Priority = (Impact + Risk) × (6 − Effort), each scored 1–5.

| # | Debt | Category | Impact | Risk | Effort | Score | Rough effort |
|---|---|---|---|---|---|---|---|
| 1 | bomxcopy has 0 commits (Napatr 8, Thanamas09 5) | Process | 2 | 5 | 1 | **35** | 10 min |
| 2 | Contract generator outputs only JS and C++, not Python | Code | 3 | 3 | 1 | **30** | 30 min |
| 3 | No shared test vectors for the frame protocol before the Python port | Test | 3 | 4 | 2 | **28** | 1–2 h |
| 4 | Sensor-node libraries not version-pinned; ENS160 library not chosen | Dependency | 2 | 3 | 1 | **25** | 10 min |
| 5 | 16 docs still describe the old design (UART, ESP-WHO, ESP32-S3) | Documentation | 3 | 3 | 2 | **24** | 1 h |
| 6 | No CI; `tools/test-firmware.ps1` runs only on Windows with ESP-IDF installed | Infrastructure | 3 | 3 | 2 | **24** | 1 h |
| 7 | Node `link.cpp` / `config.h` carry UART and loopback-test code that won't be used | Code | 3 | 2 | 2 | **20** | Do with D1 |
| 8 | Node firmware is a blocking `loop()` (ACK wait up to ~400 ms, blocking ultrasonic read) | Architecture | 4 | 4 | 4 | **16** | 1 day |
| 9 | Node → Pi frames will be unauthenticated over Wi-Fi UDP | Security | 2 | 3 | 3 | **15** | 2–3 h |

## Details and justification

### 1. Missing commits from one member (M8)
M8 requires commits from every member; a missing M item costs −2. This is the cheapest fix with the highest risk. bomxcopy should make a real contribution now (for example README credits, `test-plan.md`, or a Pi gateway module), not a token commit at the end.

### 2. Python output for the contract generator
`tools/sync-contract.mjs` generates `dashboard/src/services/contract.generated.js` and `gateway/include/contract.generated.h` from `docs/contract.json`. The Pi gateway has no generated file, so topic names and timeouts would be hard-coded in Python and drift from the dashboard. Add a `gateway-pi/contract_generated.py` target; the existing `--check` mode then covers it too.

### 3. Shared test vectors for the frame protocol and door logic
The Python gateway must parse exactly the same bytes as the C node (node ID, SEQ, CRC16, ACK). Save a few real frames as hex in `shared/protocol/test-vectors.json` (valid frame, bad CRC, duplicate SEQ, ACK) and test both the C code and the Python parser against them. Port the cases in `gateway/test/host/logic_test.cpp` to pytest before porting `door_controller.cpp`, so the Python door state machine is checked against the same expectations.

### 4. Pin library versions
`sensor-node/platformio.ini` lists `adafruit/DHT sensor library` and `adafruit/Adafruit Unified Sensor` without versions, so a library release can break the build right before the demo. Pin versions and choose the ENS160 library (open TODO).

### 5. Outdated docs
`docs/wiring.md`, `pin-map.md`, `uart-link-checks.md`, `framework-decision.md`, `local-board-test.md`, `verification.md`, `LOCAL-IMPORT.md` and others contradict `Smart_Garage_Handoff.md`. Graders read the repo, so move superseded docs to `docs/archive/` and update the rest. The README credits section still lists ESP-WHO.

### 6. CI
Add one GitHub Actions workflow that runs the dashboard tests, `node tools/sync-contract.mjs --check`, and the Python gateway tests (pytest). It gives evidence for the test section of the report and catches contract drift automatically.

### 7. Remove unused transports on the node
When the Wi-Fi UDP transport (D1) is added, remove the UART path and `LINK_LOOPBACK_TEST` instead of adding a third `#if` branch to `link.cpp`.

### 8. Blocking node firmware
`link_send` waits for ACKs (100 ms × up to 4 tries) and the ultrasonic read blocks, all inside `loop()`. The planned FreeRTOS tasks and queues (E1) and an ECHO-edge ISR with deferred processing (E2) fix this, so treat it as planned feature work rather than separate cleanup.

### 9. Authentication on the node link
ESP-NOW encryption (`TODO(E5)` in `link.cpp` and `node_link.cpp`) no longer applies once the link moves to UDP, but anyone on the same hotspot could then send fake frames. For E5, add a short HMAC using a shared key from the git-ignored `secrets.h`, or state "trusted local network" as a limitation in the report.

## Leave as is for now

- `gateway/`, `camera-test/` and `tools/uart_probe.py`: keep as reference until the Pi gateway works, then move to an archive folder.
- Dashboard demo simulator (`demo.js`): only active with `?mode=demo`, which is acceptable.
- `dashboard/server/parking.js`: more elaborate than one sensor needs, but tested and working.

## Smaller items

- LDR threshold and wiring direction are still TODO in `sensor-node/include/config.h` and `env_sensors.cpp`; calibrate on the real model.
