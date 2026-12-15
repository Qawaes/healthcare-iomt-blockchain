
#include <Adafruit_MLX90614.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Wire.h>
#include <esp_system.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "AlertController.h"
#include "PulseDetector.h"
#include "config.h"
#include "secrets.h"
#include "Types.h"

#define FW_BUILD "r10-2026-11-29"

// Weak Wi-Fi (-70 dBm) and a busy backend produced "read Timeout"; allow more time.
// (Overrides config.h so your edited copy of that file can stay as it is.)
#undef HTTP_TIMEOUT_MS
#define HTTP_TIMEOUT_MS 8000
// A BPM measured in the last few seconds is still sent if the detector is
// momentarily unsure (finger twitch). Older values are never sent.
#define HR_HOLD_MS 8000

//settings
static Settings cfg;
static Preferences prefs;

static String trimmed(String v) {
  v.trim();
  return v;
}

static void loadSettings() {
  prefs.begin("iomt", true);
  cfg.ssid = prefs.getString("ssid", WIFI_SSID);
  cfg.pass = prefs.getString("pass", WIFI_PASSWORD);
  cfg.backend = prefs.getString("backend", BACKEND_BASE_URL);
  cfg.deviceId = prefs.getString("device", DEVICE_ID);
  cfg.token = prefs.getString("token", DEVICE_TOKEN);
  cfg.patientId = prefs.getString("patient", PATIENT_ID);
  cfg.actorId = prefs.getString("actor", ACTOR_ID);
  prefs.end();
  while (cfg.backend.endsWith("/")) cfg.backend.remove(cfg.backend.length() - 1);
}

static bool placeholder(const String& v) { return v.length() == 0 || v.indexOf("CHANGE_ME") >= 0; }

static bool settingsComplete() {
  return !placeholder(cfg.ssid) && !placeholder(cfg.backend) && !placeholder(cfg.deviceId) &&
         !placeholder(cfg.token) && !placeholder(cfg.patientId) && !placeholder(cfg.actorId) &&
         cfg.token.length() >= 32;
}

// ------------------------------------------------------------- shared state
static Snapshot gSnap;
static SemaphoreHandle_t gMutex;

static QueueHandle_t gAlertQueue;

static NetStats gStats;

// ------------------------------------------------------------------ sensors
static Adafruit_MLX90614 mlx;
static PulseDetector pulse;
static AlertController alertCtl;    // red LED + buzzer (security alarm)
static AlertController successCtl;  // green LED only (correct login)

static const int TEMP_RING = 5;
static float tempRing[TEMP_RING];
static uint32_t tempRingAt[TEMP_RING];
static int tempRingCount = 0, tempRingHead = 0;
static int tempFailStreak = 0;
static uint32_t nextMlxRetryMs = 0;

static void ringPush(float v, uint32_t now) {
  tempRing[tempRingHead] = v;
  tempRingAt[tempRingHead] = now;
  tempRingHead = (tempRingHead + 1) % TEMP_RING;
  if (tempRingCount < TEMP_RING) tempRingCount++;
}

// Median of samples taken within the last 5 s; false if too few.
static bool ringMedian(uint32_t now, float* out) {
  float v[TEMP_RING];
  int n = 0;
  for (int i = 0; i < tempRingCount; i++) {
    if ((uint32_t)(now - tempRingAt[i]) <= MEASUREMENT_MAX_AGE_MS) v[n++] = tempRing[i];
  }
  if (n < MIN_TEMP_SAMPLES) return false;
  for (int i = 1; i < n; i++) {
    float k = v[i];
    int j = i - 1;
    while (j >= 0 && v[j] > k) { v[j + 1] = v[j]; j--; }
    v[j + 1] = k;
  }
  *out = v[n / 2];
  return true;
}

static bool mlxBegin() {
  return mlx.begin();  // default address 0x5A on the configured Wire bus
}

static void sampleTemperature(uint32_t now) {
  if (!gSnap.mlxReady) {
    if ((int32_t)(now - nextMlxRetryMs) < 0) return;
    nextMlxRetryMs = now + 10000;
    gSnap.mlxReady = mlxBegin();
    Serial.println(gSnap.mlxReady ? "MLX90614: initialised" : "MLX90614: not detected (check 3.3V, SDA, SCL)");
    if (!gSnap.mlxReady) return;
    tempFailStreak = 0;
  }
  // Object (surface) temperature in deg C. NOT core body temperature.
  float t = mlx.readObjectTempC();
    if (!isfinite(t) || t < TEMP_MIN_C || t > TEMP_MAX_C) {
    // Out of range or an I2C/CRC failure: never fabricate a value.
    if (++tempFailStreak >= 10) {
      gSnap.mlxReady = false;  // re-initialise later
      tempRingCount = 0;
      Serial.println("MLX90614: repeated invalid readings; will re-initialise");
    }
    return;
  }
  tempFailStreak = 0;
  ringPush(t, now);
}

static void publishSnapshot(uint32_t now) {
  float median;
  const bool tOk = ringMedian(now, &median);
  const bool hOk = pulse.hasValidBpm(now);
  if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(5)) == pdTRUE) {
    gSnap.tempValid = tOk;
    if (tOk) { gSnap.tempC = median; gSnap.tempAtMs = now; }
    gSnap.hrValid = hOk;
    if (hOk) { gSnap.bpm = pulse.bpm(); gSnap.hrAtMs = now; }
    xSemaphoreGive(gMutex);
  }
}

// ------------------------------------------------------------ LED / buzzer
static bool buzzerOn = false;

static void driveOutputs() {
  digitalWrite(RED_LED_PIN, alertCtl.led() ? HIGH : LOW);
  digitalWrite(GREEN_LED_PIN, successCtl.led() ? HIGH : LOW);
  // Both outcomes sound the buzzer: short beep (login OK), prolonged (alarm).
  const bool want = alertCtl.buzzer() || successCtl.buzzer();
  if (want == buzzerOn) return;
  buzzerOn = want;
#if BUZZER_ACTIVE
  digitalWrite(BUZZER_PIN, want ? HIGH : LOW);
#else
  if (want) tone(BUZZER_PIN, BUZZER_FREQ_HZ);
  else noTone(BUZZER_PIN);
#endif
}

static void allOutputsOff() {
  digitalWrite(RED_LED_PIN, LOW);
  digitalWrite(GREEN_LED_PIN, LOW);
#if BUZZER_ACTIVE
  digitalWrite(BUZZER_PIN, LOW);
#else
  noTone(BUZZER_PIN);
#endif
  buzzerOn = false;
}

// ------------------------------------------------------------------ network
static uint32_t bootId = 0, readingSeq = 0;
static uint32_t lastAlertId = 0;

static Pending pending;
static char lastBackendMessage[120];

static void captureBackendMessage(const String& response) {
  JsonDocument doc;
  if (deserializeJson(doc, response)) {
    snprintf(lastBackendMessage, sizeof lastBackendMessage, "invalid JSON response");
    return;
  }
  const char* status = doc["status"] | "";
  const char* message = doc["message"] | "";
  const char* detail = doc["detail"] | "";  // FastAPI error text (401/403/503 ...)
  if (!message[0]) message = detail;
  snprintf(lastBackendMessage, sizeof lastBackendMessage, "%s%s%s",
           status, status[0] && message[0] ? ": " : "", message);
}


// Network clients live for the whole run. HTTPClient's destructor calls
// stop() on the client it was given, so a client declared AFTER the
// HTTPClient in a function is already destroyed by then. That use-after-free
// corrupted lwIP buffers and crashed with "pbuf_free ... p->ref > 0".
static WiFiClient gPlainClient;
static WiFiClientSecure gSecureClient;

// Opens an HTTP(S) request to a backend path. Caller must call http.end().
static bool beginRequest(HTTPClient& http, WiFiClient& plain, WiFiClientSecure& secure, const String& path) {
  http.setReuse(false);  // one request per connection, always closed
  http.setConnectTimeout(HTTP_CONNECT_TIMEOUT_MS);
  http.setTimeout(HTTP_TIMEOUT_MS);
  const String url = cfg.backend + path;
  if (cfg.backend.startsWith("https://")) {
#ifdef BACKEND_CA_CERT
    secure.setCACert(BACKEND_CA_CERT);
    if (!http.begin(secure, url)) return false;
#else
    Serial.println("https backend needs BACKEND_CA_CERT in secrets.h; refusing insecure TLS");
    return false;
#endif
  } else if (cfg.backend.startsWith("http://")) {
    if (!http.begin(plain, url)) return false;
  } else {
    return false;
  }
  http.addHeader("Connection", "close");
  http.addHeader("X-Device-ID", cfg.deviceId);
  http.addHeader("X-Device-Token", cfg.token);  // never printed
  return true;
}

static SendResult postReading(const Pending& p) {
  lastBackendMessage[0] = '\0';
  WiFiClient& plain = gPlainClient;
  WiFiClientSecure& secure = gSecureClient;
  HTTPClient http;  // declared AFTER the clients it uses
  if (!beginRequest(http, plain, secure, "/sensor-readings")) {
    gStats.lastHttp = -1;
    snprintf(lastBackendMessage, sizeof lastBackendMessage, "could not initialize request");
    return SEND_RETRY;
  }
  http.addHeader("Content-Type", "application/json");

  char body[320];
  int n;
  if (p.hasHr) {
    n = snprintf(body, sizeof body,
                 "{\"patient_id\":\"%s\",\"device_id\":\"%s\",\"actor_id\":\"%s\","
                 "\"temperature\":%.2f,\"heart_rate\":%d,\"client_reading_id\":\"%s\"}",
                 cfg.patientId.c_str(), cfg.deviceId.c_str(), cfg.actorId.c_str(), p.tempC, p.bpm, p.id);
  } else {
    n = snprintf(body, sizeof body,
                 "{\"patient_id\":\"%s\",\"device_id\":\"%s\",\"actor_id\":\"%s\","
                 "\"temperature\":%.2f,\"client_reading_id\":\"%s\"}",
                 cfg.patientId.c_str(), cfg.deviceId.c_str(), cfg.actorId.c_str(), p.tempC, p.id);
  }
  if (n <= 0 || n >= (int)sizeof body) { http.end(); return SEND_DROP; }

  const int code = http.POST((uint8_t*)body, (size_t)n);
  gStats.lastHttp = code;
  String response;
  if (code > 0 && http.getSize() <= MAX_RESPONSE_BYTES) response = http.getString();
  http.end();
  plain.stop();
  secure.stop();

  if (code <= 0) {
    const String error = HTTPClient::errorToString(code);
    snprintf(lastBackendMessage, sizeof lastBackendMessage, "%s", error.c_str());
  } else if (response.length()) {
    captureBackendMessage(response);
  }

  if (code == 401 || code == 403) return SEND_AUTH;
  if (code == 400 || code == 422) return SEND_DROP;  // our payload is invalid; retrying cannot help
  if (code != 200) return SEND_RETRY;                // timeout (<=0), 429, 5xx ...

  JsonDocument doc;
  if (deserializeJson(doc, response)) {
    snprintf(lastBackendMessage, sizeof lastBackendMessage, "invalid JSON response");
    return SEND_RETRY;  // malformed reply: retry (same id => no duplicate)
  }
  const char* status = doc["status"] | "";
  if (strcmp(status, "accepted") == 0) return SEND_OK;  // includes duplicate=true
  if (strcmp(status, "rejected") == 0) return SEND_DROP;
  return SEND_RETRY;  // "error" or unknown
}

// Signed age. The sensor loop stamps measurements on another core, so a stamp
// can be NEWER than a 'now' read earlier by this task; unsigned subtraction
// would wrap to ~4 billion and make fresh data look ancient.
static bool isFresh(uint32_t stampMs) {
  const int32_t age = (int32_t)(millis() - stampMs);
  return age <= (int32_t)MEASUREMENT_MAX_AGE_MS;
}

static bool isFreshWithin(uint32_t stampMs, uint32_t maxAgeMs) {
  if (stampMs == 0) return false;  // never measured
  return (int32_t)(millis() - stampMs) <= (int32_t)maxAgeMs;
}

static void maybeCreatePending(uint32_t now, uint32_t* nextSendMs) {
  if (pending.active || (int32_t)(now - *nextSendMs) < 0) return;
  *nextSendMs = now + SEND_INTERVAL_MS;

  Snapshot s;
  xSemaphoreTake(gMutex, portMAX_DELAY);
  s = gSnap;
  xSemaphoreGive(gMutex);

  const bool tempFresh = s.tempValid && isFresh(s.tempAtMs);
  if (!tempFresh) {
    Serial.println("No valid temperature; nothing sent");
    return;
  }
  pending.active = true;
  snprintf(pending.id, sizeof pending.id, "%08lx-%08lx", (unsigned long)bootId, (unsigned long)readingSeq++);
  pending.tempC = s.tempC;
  pending.hasHr = s.bpm > 0 && isFreshWithin(s.hrAtMs, HR_HOLD_MS);
  pending.bpm = s.bpm;
  pending.attempts = 0;
  pending.nextAttemptMs = now;
}

static void trySendPending(uint32_t now) {
  if (!pending.active || (int32_t)(now - pending.nextAttemptMs) < 0) return;
  const SendResult r = postReading(pending);
  pending.attempts++;
  switch (r) {
    case SEND_OK:
      gStats.sent++;
      pending.active = false;
      break;
    case SEND_DROP:
      gStats.dropped++;
      Serial.printf("Reading rejected by backend (HTTP %d): %s; dropped\n",
                    (int)gStats.lastHttp, lastBackendMessage);
      pending.active = false;
      break;
    case SEND_AUTH:
      gStats.authFailures++;
      Serial.printf("Backend rejected device credentials (HTTP %d): %s\n",
                    (int)gStats.lastHttp, lastBackendMessage);
      pending.nextAttemptMs = now + 60000UL;  // slow retry, same id
      if (pending.attempts >= MAX_SEND_ATTEMPTS) { gStats.dropped++; pending.active = false; }
      break;
    default: {
      gStats.retries++;
      if (pending.attempts >= MAX_SEND_ATTEMPTS) {
        gStats.dropped++;
        Serial.printf("Giving up after backend request failures (HTTP %d): %s\n",
                      (int)gStats.lastHttp, lastBackendMessage);
        pending.active = false;
      } else {
        Serial.printf("Backend request failed (HTTP %d): %s\n",
                      (int)gStats.lastHttp, lastBackendMessage);
        uint32_t backoff = 2000UL << (pending.attempts - 1);  // 2,4,8,16,32 s
        if (backoff > 30000UL) backoff = 30000UL;
        pending.nextAttemptMs = now + backoff;
      }
    }
  }
}

static uint32_t lastAlertLogMs = 0;

// Explains WHY the backend is unreachable: wrong IP/port, firewall, or not
// running. Prints only host:port and our own network info (never secrets).
static void probeBackend() {
  String hostPort = cfg.backend;
  const int scheme = hostPort.indexOf("://");
  if (scheme >= 0) hostPort = hostPort.substring(scheme + 3);
  const int slash = hostPort.indexOf('/');
  if (slash >= 0) hostPort = hostPort.substring(0, slash);
  String host = hostPort;
  int port = cfg.backend.startsWith("https://") ? 443 : 80;
  const int colon = hostPort.indexOf(':');
  if (colon >= 0) {
    host = hostPort.substring(0, colon);
    port = hostPort.substring(colon + 1).toInt();
  }
  WiFiClient probe;
  const bool ok = probe.connect(host.c_str(), (uint16_t)port, 3000);
  probe.stop();
  Serial.printf("Backend probe %s:%d -> %s | ESP32 %s, gateway %s, RSSI %d dBm\n", host.c_str(), port,
                ok ? "TCP OK (server is listening)" : "TCP FAILED (backend not running, wrong IP/port, or firewall)",
                WiFi.localIP().toString().c_str(), WiFi.gatewayIP().toString().c_str(), (int)WiFi.RSSI());
  if (!ok) Serial.println("  Check on the PC: backend running? 'ss -ltn | grep 8000'; PC IP = BACKEND_BASE_URL host? 'hostname -I'; 'sudo ufw allow 8000/tcp'");
}

static void pollAlerts(uint32_t now) {
  WiFiClient& plain = gPlainClient;
  WiFiClientSecure& secure = gSecureClient;
  HTTPClient http;  // declared AFTER the clients it uses
  char path[48];
  snprintf(path, sizeof path, "/device/alerts?after_id=%lu", (unsigned long)lastAlertId);
  if (!beginRequest(http, plain, secure, path)) return;

  const int code = http.GET();
  String response;
  if (code == 200 && http.getSize() <= MAX_RESPONSE_BYTES) response = http.getString();
  http.end();
  plain.stop();
  secure.stop();

  if (code != 200) {
    if ((uint32_t)(now - lastAlertLogMs) > 30000UL) {
      lastAlertLogMs = now;
      if (code <= 0) {
        const String error = HTTPClient::errorToString(code);
        Serial.printf("Alert poll failed (HTTP %d): %s\n", code, error.c_str());
        probeBackend();
      } else {
        Serial.printf("Alert poll failed (HTTP %d)\n", code);
      }
    }
    return;  // nothing is triggered on failure; outputs stay off
  }

  JsonDocument doc;
  if (deserializeJson(doc, response)) return;

  uint32_t newest = lastAlertId;
  JsonArray alerts = doc["alerts"].as<JsonArray>();
  for (JsonObject a : alerts) {
    const uint32_t id = a["id"] | 0;
    if (id <= lastAlertId) continue;  // replay / duplicate
    if (id > newest) newest = id;
    const uint32_t age = a["age_ms"] | 0xFFFFFFFFu;
    const uint32_t ttl = a["ttl_ms"] | 0;
    if (age > ALERT_MAX_AGE_MS || ttl == 0) continue;  // stale
    AlertCmd cmd;
    cmd.ledMs = a["led_ms"] | 0;
    JsonObject b = a["buzzer"].as<JsonObject>();
    cmd.beeps = (uint8_t)(b["beeps"] | 0);
    cmd.onMs = b["on_ms"] | 250;
    cmd.offMs = b["off_ms"] | 180;
    const char* led = a["led"] | "red";
    cmd.green = strcmp(led, "green") == 0;
    gStats.alertsSeen++;
    xQueueSend(gAlertQueue, &cmd, 0);  // never blocks; AlertController caps values
  }
  const uint32_t latest = doc["latest_id"] | 0;
  if (latest > newest) newest = latest;
  lastAlertId = newest;
}

static void networkTask(void*) {
  uint32_t nextWifiAttempt = 0, wifiBackoff = 2000, nextSend = 0, nextPoll = 0;
  bool wifiStarted = false;
  for (;;) {
    const uint32_t now = millis();
    if (!settingsComplete()) {
      vTaskDelay(pdMS_TO_TICKS(1000));
      continue;
    }
    if (WiFi.status() != WL_CONNECTED) {
      gStats.wifiUp = false;
      if ((int32_t)(now - nextWifiAttempt) >= 0) {
        if (wifiStarted) WiFi.disconnect();
        WiFi.mode(WIFI_STA);
        WiFi.begin(cfg.ssid.c_str(), cfg.pass.c_str());
        wifiStarted = true;
        nextWifiAttempt = now + wifiBackoff;
        wifiBackoff = wifiBackoff * 2 > 60000UL ? 60000UL : wifiBackoff * 2;
        Serial.println("Wi-Fi: connecting...");
      }
      vTaskDelay(pdMS_TO_TICKS(200));
      continue;
    }
    if (!gStats.wifiUp) {
      gStats.wifiUp = true;
      wifiBackoff = 2000;
      Serial.printf("Wi-Fi: connected, IP %s\n", WiFi.localIP().toString().c_str());
    }
    if ((int32_t)(now - nextPoll) >= 0) {
      nextPoll = now + ALERT_POLL_MS;
      pollAlerts(now);
    }
    maybeCreatePending(now, &nextSend);
    trySendPending(millis());
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

// --------------------------------------------------------- serial provisioning
// Commands (USB serial, 115200 baud). Secret values are never echoed:
//   help | status | set <ssid|pass|backend|device|token|patient|actor> <value>
//   clear | reboot
static uint32_t plotUntilMs = 0;
static int lastRawPulse = 0;

// ---- pulse self-diagnosis ('pulse' command): 10 s of statistics + a verdict ----
static bool diagActive = false;
static uint32_t diagUntilMs = 0, diagN = 0, diagRail = 0, diagRising = 0;
static int diagMin = 4095, diagMax = 0;
static float diagEma = 0;
static bool diagAbove = false;

static void diagStart() {
  diagActive = true;
  diagUntilMs = millis() + 10000UL;
  diagN = diagRail = diagRising = 0;
  diagMin = 4095;
  diagMax = 0;
  diagEma = 0;
  diagAbove = false;
  Serial.println("Pulse diagnosis: rest a fingertip lightly on the FRONT of the HW-827 (round LED side) and keep still for 10 s...");
}

static void diagFeed(int v) {
  if (!diagActive) return;
  diagN++;
  if (v <= 8 || v >= 4087) diagRail++;
  if (v < diagMin) diagMin = v;
  if (v > diagMax) diagMax = v;
  if (diagN == 1) diagEma = (float)v;
  diagEma += ((float)v - diagEma) / 64.0f;
  if (!diagAbove && (float)v > diagEma + 25.0f) { diagAbove = true; diagRising++; }
  else if (diagAbove && (float)v < diagEma - 25.0f) diagAbove = false;
}

static void diagFinish() {
  diagActive = false;
  const int p2p = diagMax - diagMin;
  const uint32_t railPct = diagN ? (diagRail * 100UL) / diagN : 0;
  Serial.printf("Pulse diagnosis: samples=%lu min=%d max=%d peak-to-peak=%d rail=%lu%% crossings=%lu (~%lu BPM)\n",
                (unsigned long)diagN, diagMin, diagMax, p2p, (unsigned long)railPct,
                (unsigned long)diagRising, (unsigned long)(diagRising * 6UL));
  if (railPct > 5) {
    Serial.println("  VERDICT: WIRING/POWER - the signal sits at 0 or 4095. Check S -> GPIO34, + -> 3.3V, - -> GND; swap the jumper wire.");
  } else if (p2p < 60) {
    Serial.println("  VERDICT: FLAT - no pulse seen. Finger not on the sensor front, sensor unpowered (its LED should glow), or S wire on the wrong pin.");
  } else if (diagRising > 40) {
    Serial.println("  VERDICT: NOISY - far too many peaks. Keep still, shade from bright light, press gently, add 0.1 uF between S and GND, shorten wires.");
  } else if (diagRising < 3) {
    Serial.println("  VERDICT: WEAK - fewer than 3 beats in 10 s. Press a little firmer or warm the finger.");
  } else {
    Serial.println("  VERDICT: USABLE signal. If the status line still says no-valid-bpm, copy this block to the developer.");
  }
}

// Median of three back-to-back reads removes single ADC glitches.
static int readPulseMedian3() {
  int a = analogRead(PULSE_PIN), b = analogRead(PULSE_PIN), c = analogRead(PULSE_PIN);
  if (a > b) { const int t = a; a = b; b = t; }
  if (b > c) { const int t = b; b = c; c = t; }
  if (a > b) { const int t = a; a = b; b = t; }
  return b;
}
static char cmdBuf[200];
static size_t cmdLen = 0;

static void handleCommand(char* line) {
  String s = trimmed(String(line));
  if (s == "help") {
    Serial.println("Commands: status | net | pulse | plot | set <ssid|pass|backend|device|token|patient|actor> <value> | clear | reboot");
  } else if (s == "status") {
    Serial.printf("wifi=%s device=%s backend=%s settings=%s\n", gStats.wifiUp ? "up" : "down",
                  cfg.deviceId.c_str(), cfg.backend.c_str(), settingsComplete() ? "complete" : "INCOMPLETE");
    Serial.printf("sent=%lu dropped=%lu retries=%lu authFail=%lu alerts=%lu lastHttp=%d\n",
                  (unsigned long)gStats.sent, (unsigned long)gStats.dropped, (unsigned long)gStats.retries,
                  (unsigned long)gStats.authFailures, (unsigned long)gStats.alertsSeen, (int)gStats.lastHttp);
  } else if (s.startsWith("set ")) {
    const int sp = s.indexOf(' ', 4);
    if (sp < 0) { Serial.println("usage: set <key> <value>"); return; }
    const String key = s.substring(4, sp);
    String value = s.substring(sp + 1);
    value.trim();
    const char* nvsKey = nullptr;
    if (key == "ssid") nvsKey = "ssid";
    else if (key == "pass") nvsKey = "pass";
    else if (key == "backend") nvsKey = "backend";
    else if (key == "device") nvsKey = "device";
    else if (key == "token") nvsKey = "token";
    else if (key == "patient") nvsKey = "patient";
    else if (key == "actor") nvsKey = "actor";
    if (!nvsKey || value.length() == 0 || value.length() > 160) { Serial.println("invalid key or value"); return; }
    if (key == "backend" && !(value.startsWith("http://") || value.startsWith("https://"))) {
      Serial.println("backend must start with http:// or https://");
      return;
    }
    prefs.begin("iomt", false);
    prefs.putString(nvsKey, value);
    prefs.end();
    Serial.printf("OK: %s saved (%u chars). Send 'reboot' to apply.\n", key.c_str(), (unsigned)value.length());
  } else if (s == "net") {
    probeBackend();
  } else if (s == "pulse") {
    diagStart();
  } else if (s == "plot") {
    plotUntilMs = millis() + 10000UL;  // raw pulse ADC for 10 s (open Serial Plotter)
    Serial.println("Plotting raw pulse signal for 10 s...");
  } else if (s == "clear") {
    prefs.begin("iomt", false);
    prefs.clear();
    prefs.end();
    Serial.println("OK: stored settings cleared. Send 'reboot'.");
  } else if (s == "reboot") {
    Serial.println("Rebooting...");
    delay(100);
    ESP.restart();
  } else if (s.length()) {
    Serial.println("unknown command; type 'help'");
  }
}

static void pollSerial() {
  while (Serial.available()) {
    const char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      cmdBuf[cmdLen] = 0;
      handleCommand(cmdBuf);
      cmdLen = 0;
    } else if (cmdLen < sizeof(cmdBuf) - 1) {
      cmdBuf[cmdLen++] = c;
    } else {
      cmdLen = 0;  // overlong line: discard
    }
  }
}

// -------------------------------------------------------------------- setup
void setup() {
  // Outputs OFF before anything else.
  pinMode(RED_LED_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  allOutputsOff();

  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("IoMT ESP32 node starting (credentials are never printed)");
  Serial.println("Firmware build: " FW_BUILD);

  loadSettings();
  if (!settingsComplete()) {
    Serial.println("Settings incomplete: provision over serial ('help'). Sensors run, network is idle.");
  }

  analogReadResolution(12);
  analogSetPinAttenuation(PULSE_PIN, ADC_11db);
  pinMode(PULSE_PIN, INPUT);

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setTimeOut(50);
  gSnap.mlxReady = mlxBegin();
  Serial.println(gSnap.mlxReady ? "MLX90614: initialised" : "MLX90614: not detected (check 3.3V, SDA, SCL)");

  bootId = esp_random();
  gMutex = xSemaphoreCreateMutex();
  gAlertQueue = xQueueCreate(4, sizeof(AlertCmd));

  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.mode(WIFI_STA);
  xTaskCreatePinnedToCore(networkTask, "net", 10240, nullptr, 1, nullptr, 0);
}

// --------------------------------------------------------------------- loop
void loop() {
  static uint32_t lastPulse = 0, lastTemp = 0, lastSnap = 0, lastStatus = 0;
  const uint32_t now = millis();

  if ((uint32_t)(now - lastPulse) >= PULSE_SAMPLE_MS) {
    lastPulse = now;
    lastRawPulse = readPulseMedian3();
    pulse.addSample(lastRawPulse, now);
    diagFeed(lastRawPulse);
  }
  if ((uint32_t)(now - lastTemp) >= TEMP_SAMPLE_MS) {
    lastTemp = now;
    sampleTemperature(now);
  }
  if ((uint32_t)(now - lastSnap) >= SNAPSHOT_MS) {
    lastSnap = now;
    publishSnapshot(now);
  }

  AlertCmd cmd;
  while (xQueueReceive(gAlertQueue, &cmd, 0) == pdTRUE) {
    if (cmd.green) {
      if (successCtl.trigger(cmd.ledMs, cmd.beeps, cmd.onMs, cmd.offMs, now)) {
        Serial.println("Login OK: green LED + short beep");
      }
    } else if (alertCtl.trigger(cmd.ledMs, cmd.beeps, cmd.onMs, cmd.offMs, now)) {
      Serial.println("SECURITY ALERT: reported by backend (red LED + long buzzer)");
    }
  }
  alertCtl.update(now);
  successCtl.update(now);
  driveOutputs();

  pollSerial();
  if (diagActive && (int32_t)(now - diagUntilMs) >= 0) diagFinish();

  static uint32_t lastPlot = 0;
  if ((int32_t)(plotUntilMs - now) > 0 && (uint32_t)(now - lastPlot) >= 20) {
    lastPlot = now;
    Serial.println(lastRawPulse);
  }

  if ((uint32_t)(now - lastStatus) >= 10000UL) {
    lastStatus = now;
    Serial.printf("wifi=%s temp=%s pulse=%s bpm=%d (amp=%d) sent=%lu retry=%lu drop=%lu\n", gStats.wifiUp ? "up" : "down",
                  gSnap.tempValid ? "ok" : "none", pulse.status() == PulseDetector::VALID ? "valid" : "no-valid-bpm",
                  pulse.bpm(), pulse.amplitude(), (unsigned long)gStats.sent, (unsigned long)gStats.retries,
                  (unsigned long)gStats.dropped);
  }
  delay(1);
}
