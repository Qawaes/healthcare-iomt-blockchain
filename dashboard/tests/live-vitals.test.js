import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import {
  deriveLiveState,
  formatAge,
  readingAgeSeconds,
  resolvePollInterval,
  validVital,
} from "../src/utils/liveVitals.js";

const SERVER = "2026-11-22T12:00:30+00:00";
const RECORDED = "2026-11-22T12:00:20+00:00";
const base = () => ({
  status: "ok",
  server_time: SERVER,
  stale_after_seconds: 30,
  last_reading_at: RECORDED,
  device_id: "ESP32_001",
  temperature: { value: 36.6, unit: "C", recorded_at: RECORDED },
  heart_rate: { value: 72, unit: "BPM", recorded_at: RECORDED },
});
const view = (overrides = {}, fetchedAtMs = 1_000, nowMs = 1_000) =>
  deriveLiveState({ data: base(), error: null, loading: false, fetchedAtMs, nowMs, ...overrides });

test("latest temperature and pulse are rendered from the API values", () => {
  const result = view();
  assert.equal(result.state, "live");
  assert.equal(result.temperature.value, 36.6);
  assert.equal(result.heartRate.value, 72);
  assert.equal(result.deviceId, "ESP32_001");
  assert.equal(result.lastReadingAt, RECORDED);
});

test("age uses the server clock plus time since fetch, not the browser clock", () => {
  assert.equal(readingAgeSeconds(base(), 1_000, 1_000), 10);
  assert.equal(readingAgeSeconds(base(), 1_000, 6_000), 15);
  assert.equal(readingAgeSeconds({}, 1_000, 6_000), null);
});

test("a reading becomes stale as time passes without a new fetch", () => {
  assert.equal(view({}, 1_000, 1_000).state, "live");
  assert.equal(view({}, 1_000, 1_000 + 25_000).state, "stale");
});

test("stale data keeps the last values but is flagged stale", () => {
  const data = { ...base(), server_time: "2026-11-22T12:10:00+00:00" };
  const result = view({ data });
  assert.equal(result.state, "stale");
  assert.equal(result.temperature.value, 36.6);
});

test("no data, loading and missing pulse are distinct states", () => {
  assert.equal(deriveLiveState({ data: null, error: null, loading: true }).state, "loading");
  assert.equal(view({ data: { status: "no_data", temperature: null, heart_rate: null } }).state, "no_data");
  const noPulse = view({ data: { ...base(), heart_rate: null } });
  assert.equal(noPulse.state, "live");
  assert.equal(noPulse.heartRate, null);
});

test("implausible or non-numeric values are never displayed", () => {
  assert.equal(validVital({ value: 500 }, { min: 30, max: 220 }), null);
  assert.equal(validVital({ value: "72" }, { min: 30, max: 220 }), null);
  assert.equal(validVital({ value: NaN }, { min: 30, max: 220 }), null);
  const result = view({ data: { ...base(), temperature: { value: 99, recorded_at: RECORDED }, heart_rate: { value: 10, recorded_at: RECORDED } } });
  assert.equal(result.state, "no_data");
});

test("errors map to session-expired, forbidden, unavailable (with last-known)", () => {
  assert.equal(view({ error: { status: 401 } }).state, "session_expired");
  assert.equal(view({ error: { status: 403 } }).state, "forbidden");
  const transient = view({ error: { status: null } });
  assert.equal(transient.state, "error");
  assert.equal(transient.lastKnown, true);
  assert.equal(view({ data: null, error: { status: 500 } }).lastKnown, false);
});

test("an integrity error from the backend is surfaced and shows no values", () => {
  const result = view({ data: { status: "integrity_error", temperature: null, heart_rate: null } });
  assert.equal(result.state, "integrity_error");
  assert.equal(result.temperature, undefined);
});

test("poll interval is configurable but clamped", () => {
  assert.equal(resolvePollInterval(undefined), 5000);
  assert.equal(resolvePollInterval("abc"), 5000);
  assert.equal(resolvePollInterval("100"), 2000);
  assert.equal(resolvePollInterval("10000"), 10000);
});

test("age formatting", () => {
  assert.equal(formatAge(null), "—");
  assert.equal(formatAge(5.9), "5s ago");
  assert.equal(formatAge(125), "2m ago");
});

test("hook avoids overlapping requests, cleans up timers and stops on 401/403", async () => {
  const hook = await readFile(new URL("../src/hooks/useLatestReadings.js", import.meta.url), "utf8");
  assert.match(hook, /clearTimeout/);
  assert.match(hook, /cancelled = true/);
  assert.match(hook, /setTimeout\(tick/);
  assert.doesNotMatch(hook, /setInterval/);
  assert.match(hook, /error\.status === 401 \|\| error\.status === 403/);
});

test("component never contains hard-coded readings", async () => {
  const component = await readFile(new URL("../src/components/LiveVitals.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(component, /36\.\d|\b7\d\b BPM/);
  assert.match(component, /useLatestReadings/);
});

test("API client targets the latest endpoint and never sends device credentials", async () => {
  const api = await readFile(new URL("../src/services/api.js", import.meta.url), "utf8");
  assert.match(api, /\/sensor-readings\/latest/);
  assert.doesNotMatch(api, /x-device-token/i);
});

test("audit panel labels every alarm kind the backend can emit", async () => {
  const panel = await readFile(new URL("../src/components/HardwareAlertsPanel.jsx", import.meta.url), "utf8");
  for (const kind of ["LOGIN_PASSWORD_FAILURE", "LOGIN_TOTP_FAILURE", "LOGIN_RATE_LIMITED", "DEVICE_AUTH_FAILURE", "LOGIN_SUCCESS"]) {
    assert.match(panel, new RegExp(kind));
  }
  assert.match(panel, /verifyHardwareAlertChain/);
});
