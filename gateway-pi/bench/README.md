# Bench tests (Raspberry Pi)

One-part checks to run on the Pi when something stops working. Stop the gateway first
(`sudo systemctl stop smart-garage`), then run from the repo root:

| Script | Checks |
|---|---|
| `python3 gateway-pi/bench/camera_check.py` | USB webcam opens, resolution and FPS, saves one frame |
| `python3 gateway-pi/bench/face_detect_check.py` | YuNet face detection on the live webcam, saves an annotated frame |
| `python3 gateway-pi/bench/recognize_check.py` | Matches live faces against `gateway-pi/faces/` |
| `python3 gateway-pi/bench/servo_test.py` | Drives the door servo by hand (angle, `open`, `close`, `sweep`) |
| `python3 gateway-pi/ultrasonic.py` | HC-SR04 distance on the Pi (part of the gateway, also runs alone) |
