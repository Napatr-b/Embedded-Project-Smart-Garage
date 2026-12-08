#include "env_sensors.h"
#include <Arduino.h>
#include <DHT.h>
#include "config.h"
#include "pins.h"

static DHT dht(PIN_DHT, DHT_TYPE);

void env_set_rgb(bool r, bool g, bool b) {
  digitalWrite(PIN_LED_R, r ? HIGH : LOW);
  digitalWrite(PIN_LED_G, g ? HIGH : LOW);
  digitalWrite(PIN_LED_B, b ? HIGH : LOW);
}

/* Garage light: the RGB LED shines white (all three colours) when it is dark. */
void env_set_light(bool on) { env_set_rgb(on, on, on); }

void env_begin() {
  pinMode(PIN_LED_R, OUTPUT);
  pinMode(PIN_LED_G, OUTPUT);
  pinMode(PIN_LED_B, OUTPUT);
  env_set_light(false);
  dht.begin();
}

uint16_t env_ldr_raw() { return (uint16_t)analogRead(PIN_LDR); }

bool env_is_dark(uint16_t raw, bool was_dark) {
  /* Two thresholds instead of one: to turn ON the reading must pass threshold + H, to turn OFF it must
   * come back past threshold - H. Direction depends on wiring: see LDR_DARK_IS_HIGH in config.h. */
  int t = LDR_DARK_THRESHOLD;
  int h = was_dark ? -LDR_HYSTERESIS : LDR_HYSTERESIS;
  return LDR_DARK_IS_HIGH ? (int)raw > t + h : (int)raw < t - h;
}

void env_read_dht(gp_readings_t *r) {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t)) r->temp_c_x100   = (int16_t)(t * 100);
  if (!isnan(h)) r->humidity_x100 = (uint16_t)(h * 100);
  /* eco2_ppm, tvoc_ppb and aqi stay 0: no air-quality sensor on this node ("no reading" to the gateway). */
}
