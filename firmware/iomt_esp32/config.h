// Non-secret hardware and timing configuration. Secrets live in secrets.h
// (git-ignored) and/or the ESP32 NVS provisioned over USB serial.
#pragma once

// ---- GPIO assignments (ESP32-WROOM DevKit; verify against your board) ----
// I2C for MLX90614 (default ESP32 I2C pins).
#define SDA_PIN 21
#define SCL_PIN 22
// HW-827 analog signal. GPIO34 is ADC1 (works while Wi-Fi is on) and
// input-only. Do NOT move this to an ADC2 pin (GPIO 0,2,4,12-15,25-27).
#define PULSE_PIN 34
// Red LED (through a 220-330 ohm resistor to GND) and buzzer driver.
#define RED_LED_PIN 26
#define BUZZER_PIN 32
// Green LED (through a 220-330 ohm resistor to GND): correct dashboard login.
// GPIO25 is only used as an output here, so ADC2/Wi-Fi limits do not apply.
#define GREEN_LED_PIN 25

// 1 = active buzzer (steady DC tone when driven HIGH), 0 = passive (tone()).
#define BUZZER_ACTIVE 1
#define BUZZER_FREQ_HZ 2000  // passive buzzers only

// ---- Timing ----
#define PULSE_SAMPLE_MS 5            // 200 Hz sampling
#define TEMP_SAMPLE_MS 500
#define SNAPSHOT_MS 250
#define SEND_INTERVAL_MS 10000UL     // time between readings
#define ALERT_POLL_MS 2000UL
#define HTTP_CONNECT_TIMEOUT_MS 3000
#define HTTP_TIMEOUT_MS 4000
#define MAX_SEND_ATTEMPTS 6          // then the reading is dropped
#define MAX_RESPONSE_BYTES 4096
#define ALERT_MAX_AGE_MS 30000UL     // ignore anything older (replay guard)
#define MEASUREMENT_MAX_AGE_MS 5000UL

// ---- Plausibility limits (must match the backend validation) ----
#define TEMP_MIN_C 20.0f
#define TEMP_MAX_C 45.0f
#define MIN_TEMP_SAMPLES 3           // valid samples needed for a reading
