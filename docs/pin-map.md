# Pin map

Matches `sensor-node/include/pins.h` and `gateway-pi/.env`. Every board and supply shares one GND.

## Gateway: Raspberry Pi 5 (BCM numbering, 3.3 V logic)

| Function | GPIO (pin) | Notes |
|---|---|---|
| Door servo signal | GPIO18 (pin 12) | Hardware PWM: `dtoverlay=pwm,pin=18,func=2` in `/boot/firmware/config.txt`. Servo power from its **own 5 V supply** (the Pi's 5 V pin resets the Pi when the servo stalls); supply GND joined to a Pi GND |
| Hall sensor (door shut tight) | GPIO17 (pin 11) | Magnet on the flap. Output pulled up to 3.3 V by the Pi, never to 5 V. `DOOR_HALL_ACTIVE=low` (most modules) or `high` |
| HC-SR04 TRIG (bay sensor) | GPIO23 (pin 16) | VCC → pin 2 (5 V), GND → pin 6. `ULTRASONIC_SOURCE=pi` |
| HC-SR04 ECHO | GPIO24 (pin 18) | ECHO is 5 V: 1k from ECHO to GPIO24, 2k from GPIO24 to GND |
| Hardware Stop button (optional) | GPIO22 (pin 15) | Internal pull-up |
| Webcam | USB 3 port | 1280x720 MJPG |

Use `gpiozero` / `lgpio`: `RPi.GPIO` and `pigpio` do not work on the Pi 5.

## Sensor node: YD ESP32-S3 N16R8

Upload and serial monitor on the port labelled USB. Avoid GPIO 3/45/46 (strapping), 19/20 (USB),
26-37 (flash + PSRAM), 43/44 (serial console). Analog inputs only on ADC1 (GPIO1-10): ADC2 stops working with Wi-Fi on.

| Function | GPIO | Notes |
|---|---|---|
| DHT11 data (blue module) | 4 | VCC 3V3; the 3-pin module has its pull-up |
| LDR module AO | 5 | ADC1, VCC 3V3. Covering it raises the reading on our module (`LDR_DARK_IS_HIGH 1`) |
| HW-479 RGB LED R / G / B | 15 / 16 / 17 | Common cathode, resistors on the module, "-" to GND. White = garage light |
| BOOT button | 0 | Onboard. Interrupt: send a reading now (E2) |
