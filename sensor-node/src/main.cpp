/*
 * Smart Garage: Sensor Node firmware (ESP32-S3 or ESP32 DOIT, Arduino; pins per board in include/pins.h)
 *
 * Each feature lives in its own file:
 *   link.cpp         Wi-Fi UDP link to the gateway: framing, ACK/retry (E4)
 *   ultrasonic.cpp   HC-SR04 distance (off on this board: the HC-SR04 is on the Pi)
 *   env_sensors.cpp  DHT11, LDR, ENS160 (stub), RGB LED lighting
 * This file runs them as 3 FreeRTOS tasks plus 2 interrupts. Feature switches are in include/config.h.
 *
 *   ISR  timer_isr   hardware timer, every SAMPLE_TICK_MS ---notify---+
 *   ISR  button_isr  BOOT button pressed  ----------------notify---+  |
 *                                                                  v  v
 *   [light_task] prio 3, core 1  reads LDR every 200 ms,     ->  [sensor_task] prio 1, core 1
 *                drives the LED, tells sensor_task when            reads DHT (+ ultrasonic),
 *                dark/light changes                                puts a message in tx_queue
 *                                                                          |
 *                                                    tx_queue (8 messages) v
 *                                                  [link_task] prio 2, core 0
 *                                                   only task that touches Wi-Fi/UDP:
 *                                                   send + wait ACK/retry, beacons
 *
 * Why tasks: link_send() can block up to (MAX_RETRIES+1) * ACK_TIMEOUT_MS = 600 ms waiting for ACKs.
 * In the old single loop() that froze the light and the sensor timing too. Now a slow link only
 * delays link_task; readings wait in the queue and the light keeps reacting.
 *
 * Why ISRs: an ISR must be tiny (no Serial, no Wi-Fi, no delay). Ours only set a notification bit
 * (xTaskNotifyFromISR) and the task does the real work. That's the "deferred interrupt" pattern.
 */
#ifndef ULTRASONIC_TEST  /* env "ultrasonic_test" builds src/ultrasonic_test.cpp instead */
#include <Arduino.h>
#include "config.h"
#include "garage_protocol.h"
#include "link.h"
#include "pins.h"
#include "ultrasonic.h"
#include "env_sensors.h"

static_assert(ENV_PERIOD_MS % SAMPLE_TICK_MS == 0 && ULTRASONIC_PERIOD_MS % SAMPLE_TICK_MS == 0,
              "ENV_PERIOD_MS and ULTRASONIC_PERIOD_MS must be multiples of SAMPLE_TICK_MS");

/* ---------- shared between tasks ---------- */

/* One message waiting to be sent: type + payload big enough for any of our payloads. */
struct TxMsg {
  uint8_t type;
  uint8_t len;
  union {
    gp_readings_t readings;
    gp_ultrasonic_t ultrasonic;
  } p;
};

static QueueHandle_t tx_queue;
static TaskHandle_t sensor_task_h, light_task_h, link_task_h;
static volatile uint32_t queue_drops = 0;   /* messages thrown away because the queue was full */

/* Written by light_task only, read by sensor_task. A 16-bit/8-bit aligned store is atomic on the
 * ESP32, so a reader never sees half a value; that's why plain volatile is enough here. */
static volatile uint16_t latest_ldr = 0;
static volatile bool light_on = false;

/* Notification bits for sensor_task (several events can arrive before it wakes; bits OR together). */
#define EVT_TICK          (1u << 0)   /* timer ISR */
#define EVT_BUTTON        (1u << 1)   /* BOOT button ISR: send a reading right now */
#define EVT_LIGHT_CHANGED (1u << 2)   /* light_task: dark/light flipped, send now so the dashboard updates */
/* Notification bit for light_task */
#define EVT_BLINK         (1u << 0)   /* button feedback: blink blue */

/* ---------- interrupts ---------- */

static hw_timer_t *sample_timer = nullptr;

/* IRAM_ATTR keeps the ISR in RAM so it still runs while flash is busy (e.g. Wi-Fi writing NVS). */
static void IRAM_ATTR timer_isr() {
  BaseType_t woken = pdFALSE;
  xTaskNotifyFromISR(sensor_task_h, EVT_TICK, eSetBits, &woken);
  portYIELD_FROM_ISR(woken);   /* if sensor_task outranks the interrupted task, switch to it now */
}

/* BOOT button. A press bounces for a few ms (many edges), so ignore edges within BUTTON_DEBOUNCE_MS
 * of the last accepted one. Tick count is ISR-safe; millis() would also work but this shows the
 * FreeRTOS FromISR API. */
static void IRAM_ATTR button_isr() {
  static TickType_t last = 0;
  TickType_t now = xTaskGetTickCountFromISR();
  if (now - last < pdMS_TO_TICKS(BUTTON_DEBOUNCE_MS)) return;
  last = now;
  BaseType_t woken = pdFALSE;
  xTaskNotifyFromISR(sensor_task_h, EVT_BUTTON, eSetBits, &woken);
  xTaskNotifyFromISR(light_task_h, EVT_BLINK, eSetBits, &woken);
  portYIELD_FROM_ISR(woken);
}

static void start_sample_timer() {
  /* The timer API changed between Arduino-ESP32 core 2.x and 3.x. */
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  sample_timer = timerBegin(1000000);                        /* 1 MHz = 1 tick per us */
  timerAttachInterrupt(sample_timer, &timer_isr);
  timerAlarm(sample_timer, (uint64_t)SAMPLE_TICK_MS * 1000, true, 0);   /* auto-reload */
#else
  sample_timer = timerBegin(0, 80, true);                    /* 80 MHz APB / 80 = 1 MHz */
  timerAttachInterrupt(sample_timer, &timer_isr, true);      /* edge-triggered */
  timerAlarmWrite(sample_timer, (uint64_t)SAMPLE_TICK_MS * 1000, true); /* auto-reload */
  timerAlarmEnable(sample_timer);
#endif
}

/* ---------- helpers ---------- */

/* Queue a message for link_task. If the queue is full (link down for a while), drop the OLDEST one:
 * the newest reading is the most useful. Never blocks, so sensor timing doesn't depend on Wi-Fi. */
static void enqueue(const TxMsg &m) {
  if (xQueueSend(tx_queue, &m, 0) != pdTRUE) {
    TxMsg old;
    xQueueReceive(tx_queue, &old, 0);
    xQueueSend(tx_queue, &m, 0);
    queue_drops++;
  }
}

/* ---------- task 1: sensor_task ---------- */

/* Sleeps until an ISR or light_task wakes it, then reads the sensors that are due. Lowest priority:
 * the DHT read takes ~25 ms and nothing else should wait for it. */
static void sensor_task(void *) {
  uint32_t ticks = 0;
  for (;;) {
    uint32_t events = 0;
    xTaskNotifyWait(0, UINT32_MAX, &events, portMAX_DELAY);   /* clear all bits on exit */
    if (events & EVT_TICK) ticks++;

#if FEATURE_ENV
    bool env_due = (events & EVT_TICK) && ticks % (ENV_PERIOD_MS / SAMPLE_TICK_MS) == 0;
    if (env_due || (events & (EVT_BUTTON | EVT_LIGHT_CHANGED))) {
      TxMsg m = {GP_MSG_READINGS, sizeof(gp_readings_t), {}};
      env_read_dht(&m.p.readings);
      m.p.readings.ldr_raw = latest_ldr;
      m.p.readings.led_on = light_on;
      enqueue(m);
      if (events & EVT_BUTTON) Serial.println("[sensor] button: reading sent now");
    }
#endif

#if FEATURE_ULTRASONIC
    if ((events & EVT_TICK) && ticks % (ULTRASONIC_PERIOD_MS / SAMPLE_TICK_MS) == 0) {
      TxMsg m = {GP_MSG_ULTRASONIC, sizeof(gp_ultrasonic_t), {}};
      m.p.ultrasonic = ultrasonic_read();
      enqueue(m);
    }
#endif

#if FEATURE_LINK_TEST
    /* Fake ULTRASONIC frame every tick: distance = 1000 + (seq % 1000), easy to spot in the gateway log. */
    if (events & EVT_TICK) {
      TxMsg m = {GP_MSG_ULTRASONIC, sizeof(gp_ultrasonic_t), {}};
      m.p.ultrasonic = {(uint16_t)(1000 + link_next_seq() % 1000), GP_US_OK};
      enqueue(m);
    }
#endif
  }
}

/* ---------- task 2: light_task ---------- */

/* Reads the LDR every LIGHT_PERIOD_MS and switches the light at once, instead of waiting for the 5 s
 * environment report. Highest priority because it is the one people see, and it only runs ~0.1 ms. */
static void light_task(void *) {
  bool dark = false;
  for (;;) {
    uint16_t raw = env_ldr_raw();
    latest_ldr = raw;
    bool now_dark = env_is_dark(raw, dark);
    if (now_dark != dark) {
      dark = now_dark;
      light_on = dark;
      env_set_light(dark);
      Serial.printf("[light] %s (ldr=%u)\n", dark ? "dark -> light ON" : "bright -> light OFF", raw);
      xTaskNotify(sensor_task_h, EVT_LIGHT_CHANGED, eSetBits);
    }

    /* The wait doubles as the 200 ms period AND a way to be woken early by the button ISR. */
    uint32_t events = 0;
    if (xTaskNotifyWait(0, UINT32_MAX, &events, pdMS_TO_TICKS(LIGHT_PERIOD_MS)) == pdTRUE &&
        (events & EVT_BLINK)) {
      for (int i = 0; i < 2; i++) {          /* two blue blinks = "button seen" */
        env_set_rgb(false, false, true);
        vTaskDelay(pdMS_TO_TICKS(80));
        env_set_rgb(false, false, false);
        vTaskDelay(pdMS_TO_TICKS(80));
      }
      env_set_light(dark);                    /* back to the real light state */
    }
  }
}

/* ---------- task 3: link_task ---------- */

static void log_sent(const TxMsg &m, uint16_t seq, bool acked, int tries) {
  LinkStats s = link_stats();
  if (m.type == GP_MSG_READINGS)
    Serial.printf("[link] seq=%u T=%.2f H=%.2f ldr=%u led=%u ", seq, m.p.readings.temp_c_x100 / 100.0,
                  m.p.readings.humidity_x100 / 100.0, m.p.readings.ldr_raw, m.p.readings.led_on);
  else if (m.p.ultrasonic.status == GP_US_OK)
    Serial.printf("[link] seq=%u dist=%u mm ", seq, m.p.ultrasonic.distance_mm);
  else
    Serial.printf("[link] seq=%u dist=NO_ECHO ", seq);
  Serial.printf("%s (tries=%d) delivered %lu/%lu\n", acked ? "ACK" : "NO ACK", tries,
                (unsigned long)s.acked, (unsigned long)s.sent);
}

/* Stack high-water mark = the least free stack a task ever had (in bytes on ESP32). If one gets
 * near 0, raise that task's stack size in config.h. Printed so we can justify the sizes. */
static void log_health() {
  Serial.printf("[rtos] free stack: sensor=%u light=%u link=%u bytes | queue=%u waiting, %lu dropped | heap=%u\n",
                (unsigned)uxTaskGetStackHighWaterMark(sensor_task_h),
                (unsigned)uxTaskGetStackHighWaterMark(light_task_h),
                (unsigned)uxTaskGetStackHighWaterMark(link_task_h),
                (unsigned)uxQueueMessagesWaiting(tx_queue), (unsigned long)queue_drops,
                (unsigned)ESP.getFreeHeap());
}

/* The only task that touches WiFiUDP, so the link code needs no locks. Waits on the queue with a
 * short timeout so link_poll() (beacons, LED, Wi-Fi status) still runs when nothing is queued. */
static void link_task(void *) {
  uint32_t last_health = millis();
  for (;;) {
    TxMsg m;
    if (xQueueReceive(tx_queue, &m, pdMS_TO_TICKS(20)) == pdTRUE) {
      uint16_t seq = link_next_seq();
      int tries = 0;
      bool acked = link_send(m.type, &m.p, m.len, &tries);   /* blocks while waiting for the ACK */
      log_sent(m, seq, acked, tries);
    }
    link_poll();
    if (millis() - last_health >= HEALTH_LOG_MS) {
      last_health = millis();
      log_health();
    }
  }
}

/* ---------- start-up ---------- */

void setup() {
  Serial.begin(115200);
  link_begin();
#if FEATURE_ULTRASONIC
  ultrasonic_begin();
#endif
  env_begin();   /* LED pins are always set up: light_task drives them */

  tx_queue = xQueueCreate(TX_QUEUE_LEN, sizeof(TxMsg));

  /* Core 0 also runs the Wi-Fi driver, so the link lives there; sensors and light on core 1. */
  xTaskCreatePinnedToCore(link_task,   "link",   LINK_STACK,   nullptr, 2, &link_task_h,   0);
  xTaskCreatePinnedToCore(sensor_task, "sensor", SENSOR_STACK, nullptr, 1, &sensor_task_h, 1);
  xTaskCreatePinnedToCore(light_task,  "light",  LIGHT_STACK,  nullptr, 3, &light_task_h,  1);

  /* Interrupts last: their ISRs notify the tasks above, so the task handles must exist first. */
  pinMode(PIN_BUTTON, INPUT_PULLUP);           /* BOOT button pulls the pin to GND when pressed */
  attachInterrupt(digitalPinToInterrupt(PIN_BUTTON), button_isr, FALLING);
  start_sample_timer();

  Serial.printf("\n[node] sensor node %d started: 3 tasks + 2 ISRs (link_test=%d ultrasonic=%d env=%d)\n",
                NODE_ID, FEATURE_LINK_TEST, FEATURE_ULTRASONIC, FEATURE_ENV);
  Serial.println("[node] press BOOT to send a reading now");
}

/* Everything runs in the tasks above, so the Arduino loop task deletes itself and frees its stack. */
void loop() { vTaskDelete(nullptr); }
#endif
