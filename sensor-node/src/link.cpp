#include "link.h"
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <string.h>
#include "config.h"
#include "garage_protocol.h"
#include "pins.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Copy include/secrets.example.h to include/secrets.h and set your hotspot's Wi-Fi name and password"
#endif

/*
 * Wi-Fi UDP transport for garage_protocol.h frames (node ID, SEQ, CRC16), one frame per datagram.
 *
 * - The node joins the hotspot (WIFI_SSID) and opens one UDP socket on GP_UDP_NODE_PORT.
 * - The gateway (Raspberry Pi) broadcasts a beacon to that port every 2 s; the node learns the
 *   gateway's IP and port from it. GATEWAY_IP in secrets.h can force a fixed address instead.
 * - Frames go to the gateway, which sends the ACK back to this socket. ACK/retry, SEQ and dedupe
 *   are the same as before (E4); only tx_frame() and the receive side are transport-specific.
 * The Wi-Fi driver reconnects by itself after the hotspot drops (robustness).
 */

static WiFiUDP udp;
static uint16_t seq = 0;            /* one counter for all message types: gateway counts gaps as loss */
static LinkStats stats = {0, 0};
static bool led_on = false;
static uint32_t led_on_since = 0;

static IPAddress gateway_ip;
static uint16_t gateway_port = GP_UDP_GATEWAY_PORT;
static bool gateway_known = false;
static bool wifi_was_up = false;
static uint32_t last_gateway_log_ms = 0;

static bool ack_seen = false;       /* set by drain_udp() when the ACK for ack_expect arrives */
static uint16_t ack_expect = 0;

/* Beacon = "SGGW" + version + gateway port (uint16 LE). See garage_protocol.h. */
static bool handle_beacon(const uint8_t *buf, int n, IPAddress from) {
  if (n != GP_BEACON_LEN || memcmp(buf, GP_BEACON_MAGIC, 4) != 0 || buf[4] != GP_VERSION) return false;
  uint16_t port = (uint16_t)(buf[5] | (buf[6] << 8));
  if (!gateway_known || gateway_ip != from || gateway_port != port) {
    gateway_ip = from;
    gateway_port = port;
    gateway_known = true;
    Serial.printf("[link] gateway found at %s:%u\n", gateway_ip.toString().c_str(), gateway_port);
  }
  return true;
}

/* Reads every waiting datagram: beacons update the gateway address, ACKs are matched to ack_expect.
 * Each datagram holds one whole frame, so the parser starts fresh for every packet. */
static void drain_udp() {
  int size;
  while ((size = udp.parsePacket()) > 0) {
    uint8_t buf[GP_MAX_FRAME];
    int n = udp.read(buf, sizeof(buf));
    if (n <= 0) continue;
    if (handle_beacon(buf, n, udp.remoteIP())) continue;
    gp_parser_t p = {};
    for (int i = 0; i < n; i++) {
      if (gp_parser_feed(&p, buf[i]) && gp_type(p.buf) == GP_MSG_ACK && gp_node_id(p.buf) == NODE_ID &&
          gp_seq(p.buf) == ack_expect) {
        ack_seen = true;
      }
    }
  }
}

void link_begin() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);              /* modem sleep delays incoming ACKs by up to ~100 ms */
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  udp.begin(GP_UDP_NODE_PORT);       /* receives beacons and ACKs; frames are sent from this port too */
  if (strlen(GATEWAY_IP) > 0 && gateway_ip.fromString(GATEWAY_IP)) {
    gateway_known = true;            /* fixed address from secrets.h: beacons can still update it */
    Serial.printf("[link] using fixed gateway %s:%u\n", GATEWAY_IP, gateway_port);
  }
  Serial.printf("[link] joining Wi-Fi \"%s\" (2.4 GHz only)...\n", WIFI_SSID);
  if (PIN_LINK_LED >= 0) {
    pinMode(PIN_LINK_LED, OUTPUT);
    digitalWrite(PIN_LINK_LED, LOW);
  }
}

/* The LED only lights when an ACK came back, so a blink proves the whole round trip:
 * node -> gateway -> gateway parsed + CRC OK -> ACK -> node. No laptop needed. */
static void led_flash() {
  if (PIN_LINK_LED < 0) return;
  digitalWrite(PIN_LINK_LED, HIGH);
  led_on = true;
  led_on_since = millis();
}

void link_poll() {
  /* Non-blocking LED off, so the flash never delays sensor reads or the next send. */
  if (led_on && millis() - led_on_since >= LINK_LED_FLASH_MS) {
    digitalWrite(PIN_LINK_LED, LOW);
    led_on = false;
  }
  bool up = WiFi.status() == WL_CONNECTED;
  if (up != wifi_was_up) {
    wifi_was_up = up;
    if (up)
      Serial.printf("[link] Wi-Fi connected, IP %s, waiting for the gateway beacon\n",
                    WiFi.localIP().toString().c_str());
    else
      Serial.println("[link] Wi-Fi lost, reconnecting...");
  }
  if (up) drain_udp();               /* pick up beacons between sends */
  if (up && !gateway_known && millis() - last_gateway_log_ms >= 5000) {
    last_gateway_log_ms = millis();
    Serial.println("[link] no gateway beacon yet: is node_link.py running on the same hotspot?");
  }
}

static void tx_frame(const uint8_t *frame, size_t n) {
  udp.beginPacket(gateway_ip, gateway_port);
  udp.write(frame, n);
  udp.endPacket();
}

static bool wait_for_ack() {
  uint32_t start = millis();
  while (millis() - start < ACK_TIMEOUT_MS) {
    drain_udp();
    if (ack_seen) return true;
    delay(1);
  }
  return false;
}

bool link_send(uint8_t type, const void *payload, uint8_t len, int *tries) {
  uint8_t frame[GP_MAX_FRAME];
  size_t n = gp_build_frame(frame, type, NODE_ID, seq, payload, len);
  if (!n) return false;

  bool acked = false;
  int attempt = 0;
  if (WiFi.status() == WL_CONNECTED && gateway_known) {
    drain_udp();                     /* drop late ACKs for older SEQs before we start waiting */
    ack_expect = seq;
    ack_seen = false;
    /* The same SEQ is resent on retry, so the gateway can drop duplicates. */
    for (; attempt <= MAX_RETRIES && !acked; attempt++) {
      tx_frame(frame, n);
      acked = wait_for_ack();
    }
  }
  /* Not connected yet: the frame counts as sent but undelivered, so the SEQ gap shows up as loss on
   * the gateway, which is what the delivery-rate metric should report. */

  stats.sent++;
  if (acked) {
    stats.acked++;
    led_flash();
  }
  if (tries) *tries = attempt;
  seq++;
  return acked;
}

uint16_t link_next_seq() { return seq; }

LinkStats link_stats() { return stats; }
