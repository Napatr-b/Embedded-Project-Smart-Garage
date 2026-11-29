#pragma once
/* Copy this file to secrets.h (git-ignored) and fill it in. Never commit secrets.h (rubric E5).
 * The ESP32 only joins 2.4 GHz networks: on an iPhone hotspot turn on "Maximize Compatibility". */

#define WIFI_SSID      "your-hotspot-name"
#define WIFI_PASSWORD  "your-hotspot-password"

/* Leave empty to find the gateway automatically from its beacon (recommended).
 * Set an IP such as "192.168.1.50" only if the network blocks broadcast packets. */
#define GATEWAY_IP     ""
