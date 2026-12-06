/*
 * HC-SR04 bench test, nothing else (no Wi-Fi, no other sensors).
 * Build with the PlatformIO env "ultrasonic_test" (platformio.ini). Pins come from include/pins.h.
 *
 * Every 0.5 s it prints:
 *   idle    = ECHO level before triggering (should be 0)
 *   rose    = did ECHO go HIGH within 50 ms of the trigger
 *   width   = how long ECHO stayed HIGH (us) -> distance
 * Type 'p' in the serial monitor for a pin check: it prints the ECHO pin level 20 times a second, so
 * you can touch the ECHO pin wire to 3V3 and then to GND and see 1 / 0. If it never changes, the pin
 * (or the jumper) is bad, not the sensor. Type 'p' again to go back.
 */
#ifdef ULTRASONIC_TEST
#include <Arduino.h>
#include "pins.h"

static bool pin_check = false;

void setup() {
  Serial.begin(115200);
  delay(1500);  // time to open the serial monitor
  pinMode(PIN_US_TRIG, OUTPUT);
  pinMode(PIN_US_ECHO, INPUT);
  digitalWrite(PIN_US_TRIG, LOW);
  Serial.printf("\n[test] HC-SR04 only. TRIG = GPIO%d, ECHO = GPIO%d. Type 'p' for the pin check.\n",
                PIN_US_TRIG, PIN_US_ECHO);
}

static void measure() {
  int idle = digitalRead(PIN_US_ECHO);
  digitalWrite(PIN_US_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_US_TRIG, LOW);

  uint32_t start = micros();
  bool rose = false;
  while (micros() - start < 50000) {
    if (digitalRead(PIN_US_ECHO) == HIGH) { rose = true; break; }
  }
  if (!rose) {
    Serial.printf("[test] idle=%d  rose=NO   -> sensor never answered (power 5V? TRIG/ECHO swapped? pin?)\n", idle);
    return;
  }
  uint32_t rise = micros();
  while (digitalRead(PIN_US_ECHO) == HIGH && micros() - rise < 60000) {}
  uint32_t width = micros() - rise;
  if (width >= 60000) {
    Serial.printf("[test] idle=%d  rose=yes  width>60ms -> no echo came back (point it at a wall)\n", idle);
    return;
  }
  Serial.printf("[test] idle=%d  rose=yes  width=%lu us  -> distance %lu mm\n", idle,
                (unsigned long)width, (unsigned long)(width * 343UL / 2000UL));
}

void loop() {
  if (Serial.available()) {
    if (Serial.read() == 'p') {
      pin_check = !pin_check;
      Serial.println(pin_check ? "[test] pin check: touch the ECHO wire to 3V3 (1) and GND (0). 'p' to stop."
                               : "[test] back to measuring");
    }
  }
  if (pin_check) {
    Serial.printf("ECHO pin GPIO%d = %d\n", PIN_US_ECHO, digitalRead(PIN_US_ECHO));
    delay(50);
    return;
  }
  measure();
  delay(500);
}
#endif
