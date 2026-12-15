// Shared types. Kept in a header (not the .ino) so the Arduino builder's
// automatic function prototypes can see them.
#pragma once
#include <Arduino.h>
#include <stdint.h>

struct Settings {
  String ssid, pass, backend, deviceId, token, patientId, actorId;
};

struct Snapshot {
  bool tempValid = false;
  float tempC = 0;
  uint32_t tempAtMs = 0;
  bool hrValid = false;
  int bpm = 0;
  uint32_t hrAtMs = 0;
  bool mlxReady = false;
};

struct AlertCmd {
  uint32_t ledMs;
  uint8_t beeps;
  uint32_t onMs;
  uint32_t offMs;
  bool green;  // true: green LED only (successful login)
};

struct NetStats {
  volatile uint32_t sent = 0, dropped = 0, retries = 0, authFailures = 0;
  volatile int lastHttp = 0;
  volatile bool wifiUp = false;
  volatile uint32_t alertsSeen = 0;
};

struct Pending {
  bool active = false;
  char id[40];
  float tempC = 0;
  bool hasHr = false;
  int bpm = 0;
  uint8_t attempts = 0;
  uint32_t nextAttemptMs = 0;
};

enum SendResult { SEND_OK, SEND_RETRY, SEND_DROP, SEND_AUTH };
