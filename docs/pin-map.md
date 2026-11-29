# Pin map (PROVISIONAL)

Map everything on paper before wiring. Update `sensor-node/include/pins.h` (and the Pi gateway config) to match.

## Gateway: Raspberry Pi 5 (40-pin header, BCM numbering, 3.3 V logic)

| Function | GPIO (pin) | Notes |
|---|---|---|
| Servo PWM | GPIO18 (pin 12) | Hardware PWM; enable the PWM overlay in `/boot/firmware/config.txt`. Servo mounted at the top of the door frame, powered from its own 5 V supply, GND shared with the Pi |
| Hall effect sensor (door closed) | GPIO17 (pin 11) | Magnet on the door. Many hall sensors (e.g. A3144) need ≥4.5 V supply: power at 5 V but pull the open-collector output up to **3.3 V** only (internal pull-up), never to 5 V. Check the module's onboard pull-up before wiring |
| Hardware Stop button (optional) | GPIO22 (pin 15) | Internal pull-up |
| Webcam | USB 3 port | 720p |

Use `gpiozero` (lgpio backend). `RPi.GPIO` and `pigpio` do not work on the Pi 5. Provisional until wired.

## Sensor Node: ESP32 DOIT DevKit V1

| Function | GPIO | Notes |
|---|---|---|
| DHT22 data | 4 | 10k pull-up |
| LDR (divider) | 34 | ADC1, input-only |
| ENS160 SDA / SCL | 21 / 22 | I2C |
| LED | 25 | via resistor/transistor |
| Ultrasonic (HC-SR04) TRIG / ECHO | 26 / 27 | Car in the bay or not. ECHO is 5 V: divider 1k (ECHO→GPIO27) + 2k (GPIO27→GND). VCC from VIN (5 V) |

The servo supply always shares GND with the Pi.
