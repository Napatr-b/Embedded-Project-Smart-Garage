# Pin map (PROVISIONAL)

Map everything on paper before wiring. Update `sensor-node/include/pins.h` (and the Pi gateway config) to match.

## Gateway: Raspberry Pi 5 (40-pin header, BCM numbering, 3.3 V logic)

| Function | GPIO (pin) | Notes |
|---|---|---|
| Servo PWM | GPIO18 (pin 12) | Hardware PWM; enable the PWM overlay in `/boot/firmware/config.txt`. Servo mounted at the top of the door frame, powered from its own 5 V supply, GND shared with the Pi |
| Hall effect sensor (door closed) | GPIO17 (pin 11) | Magnet on the door. Many hall sensors (e.g. A3144) need ≥4.5 V supply: power at 5 V but pull the open-collector output up to **3.3 V** only (internal pull-up), never to 5 V. Check the module's onboard pull-up before wiring |
| Hardware Stop button (optional) | GPIO22 (pin 15) | Internal pull-up |
| HC-SR04 TRIG (bay sensor, `ULTRASONIC_SOURCE=pi`) | GPIO23 (pin 16) | VCC → pin 2 (5V), GND → pin 6 |
| HC-SR04 ECHO | GPIO24 (pin 18) | ECHO is 5 V: 10k from ECHO to GPIO24, 20k (two 10k) from GPIO24 to GND |
| Webcam | USB 3 port | 720p |

Use `gpiozero` (lgpio backend). `RPi.GPIO` and `pigpio` do not work on the Pi 5. Provisional until wired.

## Sensor Node: YD ESP32-S3 N16R8 (current board)

PlatformIO env `esp32s3` (default). Upload and serial monitor on the port labelled USB. Do not use GPIO 0/3/45/46 (strapping), 19/20 (USB), 26-37 (flash + PSRAM), 43/44 (serial console).

| Function | GPIO | Notes |
|---|---|---|
| DHT11 data (blue module) | 4 | VCC 3V3; 3-pin module has its pull-up (bare sensor: 10k to 3V3) |
| LDR module AO (or bare LDR divider) | 5 | ADC1. VCC 3V3. Bare LDR: 3V3 → LDR → GPIO5 → 10k → GND |
| HW-479 RGB LED R / G / B | 15 / 16 / 17 | Common cathode, resistors on the module, "-" to GND. White = garage light |
| Ultrasonic (HC-SR04) TRIG / ECHO | 6 / 7 | Not used now: the board's 5V pin gives ~1.8 V (IN-OUT pad open), so the HC-SR04 is on the Pi |
| ENS160 SDA / SCL | 8 / 9 | I2C, not wired yet |

## Previous sensor node: ESP32 DOIT DevKit V1 (broken)

PlatformIO env `esp32doit`.

| Function | GPIO | Notes |
|---|---|---|
| DHT11 data (blue module) | 4 | VCC 3V3; 3-pin module has its pull-up (bare sensor: 10k to 3V3) |
| LDR module AO (or bare LDR divider) | 34 | ADC1, input-only. VCC 3V3. Bare LDR: 3V3 → LDR → GPIO34 → 10k → GND |
| ENS160 SDA / SCL | 21 / 22 | I2C |
| HW-479 RGB LED R / G / B | 25 / 32 / 33 | Common cathode, resistors on the module, "-" to GND. White = garage light |
| Ultrasonic (HC-SR04) TRIG / ECHO | 26 / 27 | Car in the bay or not. ECHO is 5 V: divider 1k (ECHO→GPIO27) + 2k (GPIO27→GND). VCC from VIN (5 V) |

The servo supply always shares GND with the Pi.
