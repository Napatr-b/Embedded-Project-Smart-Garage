#pragma once
/* Sensor node settings. Feature switches let us test one sensor at a time. */

#define NODE_ID              1      /* unique per node; carried in every frame (scalability) */

/* Link to the gateway: Wi-Fi UDP (see docs/protocol.md). Wi-Fi name/password go in include/secrets.h. */

/* ACK/retry (E4) */
#define ACK_TIMEOUT_MS       150    /* UDP round trip through a phone hotspot is usually 5-50 ms, with spikes */
#define MAX_RETRIES          3      /* resend up to 3 more times when no ACK (E4) */
#define LINK_LED_FLASH_MS    40     /* PIN_LINK_LED flash length per ACK: steady 1 Hz blink = link OK */

/* Features: 1 = read and send, 0 = skip */
#define FEATURE_LINK_TEST    0      /* 1 = send a fake test pattern every second, no sensors needed.
                                       Use it to test the link alone. Set back to 0 for real data. */
#define FEATURE_ULTRASONIC   0      /* HC-SR04 -> GP_MSG_ULTRASONIC. 0 = the HC-SR04 is wired to the Pi
                                       instead (ULTRASONIC_SOURCE=pi): this board's 5V pin can't power it */
#define FEATURE_ENV          1      /* DHT11 + LDR + RGB LED (+ ENS160 later) -> GP_MSG_READINGS.
                                       Set 0 if those sensors are unplugged, so the gateway
                                       doesn't log zeros as real readings. */

#define ULTRASONIC_PERIOD_MS 1000
#define ENV_PERIOD_MS        5000

#define DHT_TYPE             DHT11  /* blue sensor = DHT11, white = DHT22 */

/* LDR: raw ADC 0-4095. Calibrate on the model: read "ldr=" in the serial monitor with the light on and
 * with the LDR covered, then set the threshold halfway between. LDR_DARK_IS_HIGH: 1 if covering it makes
 * the number go UP (many AO modules do this), 0 if it goes DOWN (bare LDR from 3V3 to D34 + 10k to GND). */
#define LDR_DARK_THRESHOLD   1500
#define LDR_DARK_IS_HIGH     0
