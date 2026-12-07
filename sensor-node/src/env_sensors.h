#pragma once
/* Environment sensors (DHT11/22, LDR, ENS160) and the RGB LED lighting.
 * Ownership with FreeRTOS (see main.cpp): the light task is the only caller of env_ldr_raw() and
 * env_set_light(); the sensor task is the only caller of env_read_dht(). One owner per piece of
 * hardware means no mutex is needed. */
#include "garage_protocol.h"

void env_begin();

/* LDR raw ADC 0..4095. */
uint16_t env_ldr_raw();

/* Dark or not, with hysteresis around LDR_DARK_THRESHOLD so the light doesn't flicker when the
 * reading sits right at the threshold. was_dark = the current state. */
bool env_is_dark(uint16_t raw, bool was_dark);

/* Garage light: RGB LED white (on) or off. */
void env_set_light(bool on);

/* One colour only, for short feedback blinks (r, g, b = on/off). */
void env_set_rgb(bool r, bool g, bool b);

/* Temperature + humidity into r (fields stay 0 when the DHT read fails). Takes ~25 ms. */
void env_read_dht(gp_readings_t *r);
