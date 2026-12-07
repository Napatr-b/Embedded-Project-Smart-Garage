#pragma once
/* Sensor node pins, see docs/pin-map.md. The board is picked by the PlatformIO env:
 *   esp32s3     YD ESP32-S3 N16R8 (current node board)
 *   esp32doit   ESP32 DOIT DevKit V1 (first node board, broken)
 * Avoid ADC2 pins for analog reads on both: ADC2 can't be used while Wi-Fi is on. */

#if defined(CONFIG_IDF_TARGET_ESP32S3)
/* ESP32-S3 N16R8. Do not use: 0/3/45/46 (strapping), 19/20 (native USB), 26-37 (flash + octal PSRAM),
 * 43/44 (UART0 = the "COM" USB port's serial). The onboard RGB LED on GPIO48 is a WS2812, not a plain
 * LED, so the link LED is off. LDR on GPIO5 = ADC1 (works with Wi-Fi on). */
#define PIN_LINK_LED  -1
#define PIN_DHT       4
#define PIN_LDR       5
#define PIN_I2C_SDA   8    /* ENS160 (S3 default I2C pins) */
#define PIN_I2C_SCL   9
/* HW-479 RGB LED module (common cathode, resistors on the module): HIGH = that colour on, "-" to GND */
#define PIN_LED_R     15
#define PIN_LED_G     16
#define PIN_LED_B     17
#define PIN_US_TRIG   6    /* HC-SR04 TRIG (3.3 V is enough) */
#define PIN_US_ECHO   11    /* HC-SR04 ECHO is 5 V: use a divider (1k top / 2k bottom) */
#define PIN_BUTTON    0    /* onboard BOOT button (input after boot): interrupt = "send a reading now" */

#else
/* ESP32 DOIT DevKit V1. GPIO34-39 are input-only (good for the LDR on ADC1). */
#define PIN_LINK_LED  2    /* onboard blue LED: flashes once per ACKed frame. -1 = off */
#define PIN_DHT       4
#define PIN_LDR       34
#define PIN_I2C_SDA   21   /* ENS160 */
#define PIN_I2C_SCL   22
#define PIN_LED_R     25
#define PIN_LED_G     32
#define PIN_LED_B     33
#define PIN_US_TRIG   26
#define PIN_US_ECHO   27
#define PIN_BUTTON    0    /* onboard BOOT button */
#endif
