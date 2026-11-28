# Pin map (PROVISIONAL)

Map everything on paper before wiring. Update `sensor-node/include/pins.h` (and the Pi gateway config) to match.

## Gateway: Raspberry Pi 5 (40-pin header, BCM numbering, 3.3 V logic)

| Function | GPIO (pin) | Notes |
|---|---|---|
| Servo PWM | GPIO18 (pin 12) | Hardware PWM; enable the PWM overlay in `/boot/firmware/config.txt`. Servo powered from its own 5 V supply, GND shared with the Pi |
| IR obstacle OUT | GPIO17 (pin 11) | Power the module from 3.3 V so OUT never exceeds 3.3 V |
| Door closed switch (optional) | GPIO27 (pin 13) | Limit or hall switch, internal pull-up |
| Hardware Stop button (optional) | GPIO22 (pin 15) | Internal pull-up |
| Webcam | USB 3 port | 720p |

Use `gpiozero` (lgpio backend). `RPi.GPIO` and `pigpio` do not work on the Pi 5. Provisional until wired.

### Previous gateway: ESP32-S3 N16R8 (reference only)

Reserved: GPIO35-37 (PSRAM), 19/20 (USB), 43/44 (UART0 console), 0/3/45/46 (strapping).

| Function | GPIO | Notes |
|---|---|---|
| UART1 TX -> node RX | 17 | |
| UART1 RX <- node TX | 18 | |
| Ultrasonic entry TRIG / ECHO | 4 / 5 | ECHO is 5 V on HC-SR04: use a divider |
| Ultrasonic bay TRIG / ECHO | 6 / 7 | same |
| IR obstacle OUT | 15 | ISR input (E2) |
| Servo PWM | 16 | servo powered from its own 5 V supply, common GND |
| Camera OV2640 DVP | TBD | ~16 signals: XCLK, PCLK, VSYNC, HREF, D0-D7, SDA, SCL, (PWDN, RESET) |

## Sensor Node: ESP32 DOIT DevKit V1

| Function | GPIO | Notes |
|---|---|---|
| UART2 RX <- gateway TX | 16 | Only if the wired link is used (PLAN.md D1) |
| UART2 TX -> gateway RX | 17 | same |
| DHT22 data | 4 | 10k pull-up |
| LDR (divider) | 34 | ADC1, input-only |
| ENS160 SDA / SCL | 21 / 22 | I2C |
| LED | 25 | via resistor/transistor |
| Ultrasonic bay (HC-SR04) TRIG / ECHO | 26 / 27 | Occupancy. ECHO is 5 V: divider 1k (ECHO→GPIO27) + 2k (GPIO27→GND). VCC from VIN (5 V) |
| Ultrasonic entrance (HC-SR04) TRIG / ECHO | 32 / 33 | Approach → face capture. Same divider on ECHO. Planned, not in `pins.h` yet |

With a wired link, both boards must share GND. The servo supply always shares GND with the Pi.
