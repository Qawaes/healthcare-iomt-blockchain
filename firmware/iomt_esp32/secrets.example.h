// Copy this file to secrets.h and edit it. secrets.h is git-ignored and must
// never be committed, pasted into chat, or printed to the serial console.
// Values here are only compile-time defaults: they can be overridden at any
// time over USB serial without re-flashing (see firmware/README_FIRMWARE.md).
#pragma once

// #define WIFI_SSID        "Supernet"
// #define WIFI_PASSWORD    "NetSuper@321.."
#define WIFI_SSID        "dekut"
#define WIFI_PASSWORD    "dekut@ict2023"
// Backend base URL, no trailing slash, e.g. http://192.168.100.125:8000
// #define BACKEND_BASE_URL "http://192.168.100.125:8000"
#define BACKEND_BASE_URL "http://172.16.124.84:8000"
// Must match an IoMTDevice row and an entry in IOMT_DEVICE_CREDENTIALS.
#define DEVICE_ID        "ESP32_001"
#define DEVICE_TOKEN     "3G7fWUWkyPDaT2JGC4COp0eyj-Q9sUqkexSdxoo7lfB6LHa6"   // >= 32 characters, unique per device
// Patient and worker are chosen by the backend workflow; the backend binds
// the device credential to ACTOR_ID and rejects mismatches.
#define PATIENT_ID       "PAT001"
#define ACTOR_ID         "HCW001"

// Optional: PEM CA certificate to use an https:// backend URL.
// #define BACKEND_CA_CERT "-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----\n"
