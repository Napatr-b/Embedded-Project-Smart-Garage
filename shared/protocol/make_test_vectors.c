/* Writes test-vectors.json: frames built by garage_protocol.h (the code the ESP32 node runs), so the
 * Python gateway can be tested against the exact same bytes (gateway-pi/tests/test_protocol.py).
 * Rebuild after changing garage_protocol.h:
 *   gcc -std=c11 -Wall -o /tmp/vectors make_test_vectors.c && /tmp/vectors > test-vectors.json */
#include <stdio.h>
#include <string.h>
#include "garage_protocol.h"

static void hex(const uint8_t *b, size_t n) {
  for (size_t i = 0; i < n; i++) printf("%02x", b[i]);
}

static void vector(const char *name, const uint8_t *f, size_t n, int valid, int last) {
  printf("    {\"name\": \"%s\", \"hex\": \"", name);
  hex(f, n);
  printf("\", \"valid\": %s}%s\n", valid ? "true" : "false", last ? "" : ",");
}

int main(void) {
  uint8_t f[GP_MAX_FRAME];
  size_t n;
  printf("{\n  \"crc16_123456789\": \"%04x\",\n  \"frames\": [\n", gp_crc16((const uint8_t *)"123456789", 9));

  gp_ultrasonic_t us = {1534, GP_US_OK};
  n = gp_build_frame(f, GP_MSG_ULTRASONIC, 1, 12, &us, sizeof(us));
  vector("ultrasonic node=1 seq=12 dist=1534mm", f, n, 1, 0);

  gp_ultrasonic_t none = {0, GP_US_NO_ECHO};
  n = gp_build_frame(f, GP_MSG_ULTRASONIC, 1, 300, &none, sizeof(none));
  vector("ultrasonic node=1 seq=300 no echo", f, n, 1, 0);

  gp_readings_t r = {2950, 6312, 1820, 540, 125, 2, 1};
  n = gp_build_frame(f, GP_MSG_READINGS, 2, 65535, &r, sizeof(r));
  vector("readings node=2 seq=65535 T=29.50 H=63.12 ldr=1820 eco2=540 tvoc=125 aqi=2 led=1", f, n, 1, 0);

  gp_readings_t cold = {-125, 4000, 4095, 400, 0, 1, 0};
  n = gp_build_frame(f, GP_MSG_READINGS, 3, 7, &cold, sizeof(cold));
  vector("readings node=3 seq=7 T=-1.25 H=40.00 ldr=4095 eco2=400 tvoc=0 aqi=1 led=0", f, n, 1, 0);

  n = gp_build_frame(f, GP_MSG_ACK, 1, 12, NULL, 0);
  vector("ack node=1 seq=12", f, n, 1, 0);

  n = gp_build_frame(f, GP_MSG_ULTRASONIC, 1, 12, &us, sizeof(us));
  f[n - 1] ^= 0xFF;
  vector("bad crc", f, n, 0, 0);

  n = gp_build_frame(f, GP_MSG_ULTRASONIC, 1, 12, &us, sizeof(us));
  vector("truncated", f, n - 1, 0, 0);

  n = gp_build_frame(f, GP_MSG_ULTRASONIC, 1, 12, &us, sizeof(us));
  f[1] = 2;
  vector("wrong version", f, n, 0, 1);

  printf("  ]\n}\n");
  return 0;
}
