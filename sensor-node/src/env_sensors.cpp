#include "env_sensors.h"
#include <Arduino.h>
#include <DHT.h>
#include "config.h"
#include "pins.h"

static DHT dht(PIN_DHT, DHT_TYPE);

/* Garage light: the RGB LED shines white (all three colours) when it is dark. */
static void light(bool on) {
  digitalWrite(PIN_LED_R, on ? HIGH : LOW);
  digitalWrite(PIN_LED_G, on ? HIGH : LOW);
  digitalWrite(PIN_LED_B, on ? HIGH : LOW);
}

void env_begin() {
  pinMode(PIN_LED_R, OUTPUT);
  pinMode(PIN_LED_G, OUTPUT);
  pinMode(PIN_LED_B, OUTPUT);
  light(false);
  dht.begin();
}

gp_readings_t env_read() {
  gp_readings_t r = {};
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t)) r.temp_c_x100   = (int16_t)(t * 100);
  if (!isnan(h)) r.humidity_x100 = (uint16_t)(h * 100);

  r.ldr_raw = analogRead(PIN_LDR);

  /* TODO: ENS160 over I2C (eco2_ppm, tvoc_ppb, aqi). Left 0 = "no reading". */

  /* Direction depends on how the LDR is wired: see LDR_DARK_IS_HIGH in config.h */
  r.led_on = LDR_DARK_IS_HIGH ? r.ldr_raw > LDR_DARK_THRESHOLD : r.ldr_raw < LDR_DARK_THRESHOLD;
  light(r.led_on);
  return r;
}
