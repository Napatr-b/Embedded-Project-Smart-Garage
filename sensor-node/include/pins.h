#pragma once
/* Sensor node pins (YD ESP32-S3 N16R8), see docs/pin-map.md.
 * Do not use: 0/3/45/46 (strapping; 0 is fine as the BOOT button input), 19/20 (native USB),
 * 26-37 (flash + octal PSRAM), 43/44 (UART0 = the "COM" port's serial).
 * Analog reads must use ADC1 pins (GPIO1-10): ADC2 can't be used while Wi-Fi is on. */

#define PIN_DHT       4    /* DHT11 data */
#define PIN_LDR       5    /* LDR module AO, ADC1 */
/* HW-479 RGB LED module (common cathode, resistors on the module): HIGH = that colour on, "-" to GND */
#define PIN_LED_R     15
#define PIN_LED_G     16
#define PIN_LED_B     17
#define PIN_BUTTON    0    /* onboard BOOT button (input after boot): interrupt = "send a reading now" */
#define PIN_LINK_LED  -1   /* the onboard LED on GPIO48 is a WS2812, not a plain LED: ACK flash off */
