#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <Adafruit_MLX90614.h>
#include <ArduinoJson.h>
#include <math.h>

// Fill in your own credentials locally. Do not publish Wi-Fi passwords or tokens.
const char* WIFI_SSID = "dekut";
const char* WIFI_PASSWORD = "";
const char* API_URL = "http://192.168.100.125/sensor-readings";
const char* ESP32_ALERT_TOKEN = "";
const char* DEVICE_ID = "ESP32_001";
const char* PATIENT_ID = "PAT001";
const char* ACTOR_ID = "HCW001";

#define SDA_PIN 21
#define SCL_PIN 22
#define HEART_PIN 34
#define GREEN_LED 25
#define RED_LED 26
#define BUZZER 32

Adafruit_MLX90614 mlx;
const int HIGH_THRESHOLD = 1900;
const int LOW_THRESHOLD = 1850;
const unsigned long MIN_BEAT_INTERVAL = 600;
const unsigned long MAX_BEAT_INTERVAL = 1200;
const unsigned long SENSOR_SEND_INTERVAL = 5000;
const unsigned long ALERT_POLL_INTERVAL = 2000;

bool aboveThreshold = false;
unsigned long lastBeat = 0;
unsigned long lastSensorSend = 0;
unsigned long lastAlertPoll = 0;
int bpm = 0;
int bpmSamples[5] = {0};
int sampleIndex = 0;
int lastAlertId = 0;
unsigned long lastReconnectAttempt = 0;

String backendBaseUrl() {
  String url = String(API_URL);
  int index = url.indexOf("/sensor-readings");
  if (index < 0) return "";
  return url.substring(0, index);
}

void failedLoginFeedback() {
  Serial.println("SECURITY ALERT: failed dashboard login detected");
  digitalWrite(GREEN_LED, LOW);
  digitalWrite(RED_LED, HIGH);
  for (int i = 0; i < 2; i++) {
    tone(BUZZER, 1800);
    delay(250);
    noTone(BUZZER);
    if (i == 0) delay(180);
  }
  digitalWrite(RED_LED, LOW);
}

void readyFeedback() {
  digitalWrite(GREEN_LED, HIGH);
  tone(BUZZER, 2000);
  delay(120);
  noTone(BUZZER);
  digitalWrite(GREEN_LED, LOW);
}

void updateHeartRate() {
  int signal = analogRead(HEART_PIN);
  unsigned long now = millis();
  if (signal > 2500) return;

  if (signal >= HIGH_THRESHOLD && !aboveThreshold) {
    aboveThreshold = true;
    if (lastBeat != 0) {
      unsigned long interval = now - lastBeat;
      if (interval >= MIN_BEAT_INTERVAL && interval <= MAX_BEAT_INTERVAL) {
        int currentBpm = 60000 / interval;
        if (currentBpm >= 50 && currentBpm <= 100) {
          bpmSamples[sampleIndex] = currentBpm;
          sampleIndex = (sampleIndex + 1) % 5;
          int total = 0, count = 0;
          for (int i = 0; i < 5; i++) {
            if (bpmSamples[i] > 0) { total += bpmSamples[i]; count++; }
          }
          if (count > 0) bpm = total / count;
        }
      }
    }
    lastBeat = now;
  }
  if (signal <= LOW_THRESHOLD) aboveThreshold = false;
}

void sendSensorReading(float temperature, int heartRate) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.setTimeout(5000);
  http.begin(API_URL);
  http.addHeader("Content-Type", "application/json");

  JsonDocument doc;
  doc["patient_id"] = PATIENT_ID;
  doc["device_id"] = DEVICE_ID;
  doc["actor_id"] = ACTOR_ID;
  doc["temperature"] = temperature;
  if (heartRate > 0) doc["heart_rate"] = heartRate;
  else doc["heart_rate"] = nullptr;

  String payload;
  serializeJson(doc, payload);
  int code = http.POST(payload);
  Serial.print("Sensor API HTTP status: ");
  Serial.println(code);
  http.end();
}

// The backend endpoint must return JSON with an "alerts" array containing IDs,
// and a "latest_event_id" field, as in the original sketch.
void pollLoginAlerts() {
  if (WiFi.status() != WL_CONNECTED || millis() - lastAlertPoll < ALERT_POLL_INTERVAL) return;
  lastAlertPoll = millis();
  String base = backendBaseUrl();
  if (base.length() == 0) { Serial.println("Invalid API_URL: missing /sensor-readings"); return; }

  String url = base + "/device-alerts/" + DEVICE_ID + "?after_id=" + String(lastAlertId);
  HTTPClient http;
  http.setTimeout(4000);
  http.begin(url);
  http.addHeader("Authorization", String("Bearer ") + ESP32_ALERT_TOKEN);
  int code = http.GET();

  if (code == 200) {
    String body = http.getString();
    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, body);
    if (err) {
      Serial.print("Alert JSON parse error: "); Serial.println(err.c_str());
    } else {
      JsonArray alerts = doc["alerts"].as<JsonArray>();
      for (JsonObject alert : alerts) {
        int id = alert["id"] | 0;
        if (id > lastAlertId) {
          lastAlertId = id;
          failedLoginFeedback();
        }
      }
      int latest = doc["latest_event_id"] | lastAlertId;
      if (latest > lastAlertId) lastAlertId = latest;
    }
  } else if (code == 401 || code == 403) {
    Serial.println("Alert endpoint denied token; check ESP32_ALERT_TOKEN in firmware and backend.");
  } else if (code > 0) {
    Serial.print("Alert endpoint HTTP status: "); Serial.println(code);
  } else {
    Serial.print("Alert polling error: "); Serial.println(http.errorToString(code));
  }
  http.end();
}

// Ignore old alerts on startup; only new failed logins after startup should beep.
void initializeAlertCursor() {
  if (WiFi.status() != WL_CONNECTED) return;
  String base = backendBaseUrl();
  if (base.length() == 0) return;
  String url = base + "/device-alerts/" + DEVICE_ID + "?after_id=0";
  HTTPClient http;
  http.setTimeout(4000);
  http.begin(url);
  http.addHeader("Authorization", String("Bearer ") + ESP32_ALERT_TOKEN);
  int code = http.GET();
  if (code == 200) {
    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, http.getString());
    if (!err) {
      lastAlertId = doc["latest_event_id"] | 0;
      Serial.print("Alert cursor initialized at event ID: "); Serial.println(lastAlertId);
    } else Serial.println("Could not parse initial alert response.");
  } else {
    Serial.print("Alert cursor initialization HTTP status: "); Serial.println(code);
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  delay(800);
  pinMode(GREEN_LED, OUTPUT);
  pinMode(RED_LED, OUTPUT);
  pinMode(BUZZER, OUTPUT);
  pinMode(HEART_PIN, INPUT);
  digitalWrite(GREEN_LED, LOW);
  digitalWrite(RED_LED, LOW);
  noTone(BUZZER);
  analogReadResolution(12);

  Serial.println("Starting I2C and MLX90614...");
  Wire.begin(SDA_PIN, SCL_PIN);
  if (!mlx.begin()) {
    Serial.println("ERROR: MLX90614 not detected; check power, SDA, and SCL.");
    while (true) {
      digitalWrite(RED_LED, HIGH); delay(300);
      digitalWrite(RED_LED, LOW); delay(300);
    }
  }
  Serial.println("MLX90614: OK");
  Serial.println("HW-827: READY");
  Serial.println("RFID disabled; monitoring starts automatically.");

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 30) {
    delay(500); Serial.print("."); attempts++;
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Wi-Fi connected. ESP32 IP: "); Serial.println(WiFi.localIP());
    initializeAlertCursor();
  } else {
    Serial.println("Wi-Fi not connected yet; reconnect will be attempted in loop.");
  }
  Serial.println("SYSTEM READY: automatic readings every 5 seconds.");
  Serial.println("New failed dashboard login alerts should sound the buzzer.");
  readyFeedback();
}

void loop() {
  updateHeartRate();

  if (WiFi.status() != WL_CONNECTED) {
    if (millis() - lastReconnectAttempt >= 10000) {
      lastReconnectAttempt = millis();
      Serial.println("Wi-Fi disconnected; reconnecting...");
      WiFi.reconnect();
    }
    delay(10);
    return;
  }

  pollLoginAlerts();

  if (millis() - lastSensorSend >= SENSOR_SEND_INTERVAL) {
    lastSensorSend = millis();
    double temperature = mlx.readObjectTempC();
    if (isnan(temperature)) {
      Serial.println("Invalid temperature reading; skipping upload.");
    } else {
      sendSensorReading((float)temperature, bpm);
    }
  }
  delay(10);
}