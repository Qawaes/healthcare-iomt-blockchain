import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import {
  deviceAuthorization,
  healthServiceDisplay,
  readingsWithMeasurement,
  requestState,
  securityEventTimestamp,
  selectAlertPatients,
  summarizeTemperatures,
  visibleNotifications,
} from "../src/utils/apiData.js";

test("dashboard alert list uses only the API monitoring status", () => {
  const patients = [
    { patient_id: "p1", monitoring_status: "NORMAL" },
    { patient_id: "p2", monitoring_status: "ALERT", alert_note: "reported note" },
    { patient_id: "p3", monitoring_status: null, temperature: 99 },
  ];
  assert.deepEqual(selectAlertPatients(patients), [patients[1]]);
  assert.deepEqual(selectAlertPatients(undefined), []);
});

test("dashboard wires the alert-specific prop rather than passing all patients as alerts", async () => {
  const dashboard = await readFile(new URL("../src/pages/Dashboard.jsx", import.meta.url), "utf8");
  assert.match(dashboard, /alertPatients=\{alertPatients\}/);
  assert.doesNotMatch(dashboard, /<PatientSummary[^>]*\spatients=/s);
});

test("device authorization maps the real authorized boolean and does not infer telemetry", () => {
  assert.deepEqual(deviceAuthorization({ authorized: true }), { label: "Authorized", tone: "emerald" });
  assert.deepEqual(deviceAuthorization({ authorized: false }), { label: "Not authorized", tone: "red" });
  assert.deepEqual(deviceAuthorization({ authorization: "AUTHORIZED" }), { label: "Unavailable", tone: "slate" });
});

test("device table uses only fields in the current GET /devices contract", async () => {
  const source = await readFile(new URL("../src/components/DeviceTable.jsx", import.meta.url), "utf8");
  assert.match(source, /deviceAuthorization\(device\)/);
  assert.match(source, /device\.device_type/);
  assert.match(source, /device\.created_at/);
  assert.doesNotMatch(source, /device\.(?:signal|patient_id|worker_id|last_reading|last_seen|status|authorization)\b/);
});

test("security event timestamp uses the backend timestamp field", () => {
  assert.equal(securityEventTimestamp({ timestamp: "2026-01-01T00:00:00Z", created_at: "legacy" }), "2026-01-01T00:00:00Z");
  assert.equal(securityEventTimestamp({ created_at: "not-the-contract" }), null);
});

test("security-event table consumes timestamp instead of created_at", async () => {
  const source = await readFile(new URL("../src/components/SecurityEventsTable.jsx", import.meta.url), "utf8");
  assert.match(source, /securityEventTimestamp\(event\)/);
  assert.doesNotMatch(source, /event\.created_at/);
});

test("patient chart helpers handle empty, nullable, and invalid numeric readings", () => {
  assert.deepEqual(readingsWithMeasurement(undefined, "temperature"), []);
  assert.deepEqual(readingsWithMeasurement([], "temperature"), []);
  const readings = [
    { temperature: 37.2, heart_rate: 72 },
    { temperature: null, heart_rate: null },
    { temperature: Number.NaN, heart_rate: "72" },
  ];
  assert.deepEqual(readingsWithMeasurement(readings, "temperature"), [readings[0]]);
  assert.deepEqual(readingsWithMeasurement(readings, "heart_rate"), [readings[0]]);
  assert.deepEqual(summarizeTemperatures(readings), { min: 37.2, average: 37.2, max: 37.2 });
  assert.equal(summarizeTemperatures([{ temperature: null }, { temperature: Number.NaN }]), null);
  assert.equal(summarizeTemperatures([]), null);
});

test("patient detail page filters all charts and tolerates missing API arrays", async () => {
  const source = await readFile(new URL("../src/pages/PatientDetails.jsx", import.meta.url), "utf8");
  assert.match(source, /Array\.isArray\(patient\.readings\)/);
  assert.match(source, /readingsWithMeasurement\(readings, "temperature"\)/);
  assert.match(source, /readingsWithMeasurement\(readings, "heart_rate"\)/);
  assert.doesNotMatch(source, /spo2|SpO₂|MAX30102/i);
  assert.match(source, /Array\.isArray\(patient\.events\)/);
  assert.match(source, /Array\.isArray\(patient\.transactions\)/);
});

test("active sensor dashboard does not present SpO2", async () => {
  const sensors = await readFile(new URL("../src/pages/Sensors.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(sensors, /spo2|SpO₂|oxygen saturation|MAX30102/i);
});

test("request state distinguishes loading, failed, empty, missing, and successful data", () => {
  assert.equal(requestState({ loading: true, error: null, data: null }), "loading");
  assert.equal(requestState({ loading: false, error: new Error("failed"), data: null }), "error");
  assert.equal(requestState({ loading: false, error: null, data: [] }), "empty");
  assert.equal(requestState({ loading: false, error: null, data: null }), "unavailable");
  assert.equal(requestState({ loading: false, error: null, data: [{ id: 1 }] }), "ready");
});

test("health rendering identifies the unconfigured gateway and qualifies backend-reported values", async () => {
  const gateway = healthServiceDisplay({
    service: "IoMT Gateway",
    status: "NOT_CONFIGURED",
    detail: "No hardware gateway service is registered",
    latency_ms: null,
  });
  assert.equal(gateway.status, "Not configured");
  assert.equal(gateway.latency, null);
  assert.match(gateway.detail, /No hardware gateway/);

  const apiReport = healthServiceDisplay({
    service: "API Server",
    status: "HEALTHY",
    detail: "FastAPI backend operational",
    latency_ms: 12,
  });
  assert.equal(apiReport.status, "API-reported: HEALTHY");
  assert.match(apiReport.latency, /reported; not independently measured/);

  const settings = await readFile(new URL("../src/pages/Settings.jsx", import.meta.url), "utf8");
  const sidebar = await readFile(new URL("../src/components/Sidebar.jsx", import.meta.url), "utf8");
  const dashboard = await readFile(new URL("../src/pages/Dashboard.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(settings, /Connected to the backend|System Secure|All services operational/);
  assert.doesNotMatch(sidebar, /System Secure|All services operational/);
  assert.doesNotMatch(dashboard, /System Secure|All services operational/);
});

test("notifications distinguish failed requests from empty results and suppress the backend synthetic notice", () => {
  assert.deepEqual(visibleNotifications([]), []);
  assert.deepEqual(
    visibleNotifications([{ id: "system-healthy", severity: "success" }]),
    [],
  );
  assert.deepEqual(
    visibleNotifications([{ id: "security-1", severity: "critical" }]),
    [{ id: "security-1", severity: "critical" }],
  );
  assert.equal(
    requestState({ loading: false, error: new Error("request failed"), data: null }),
    "error",
  );
  assert.equal(requestState({ loading: false, error: null, data: [] }), "empty");
});

test("dashboard and IDS render secondary request failures as errors, not empty results", async () => {
  const dashboard = await readFile(new URL("../src/pages/Dashboard.jsx", import.meta.url), "utf8");
  const ids = await readFile(new URL("../src/pages/IDS.jsx", import.meta.url), "utf8");
  assert.match(dashboard, /devices\.error \? <ErrorState/);
  assert.match(dashboard, /transactions\.error \? <ErrorState/);
  assert.match(dashboard, /events\.error \? <ErrorState/);
  assert.match(ids, /activity\.error \? <Panel[^]*?ErrorState/);
  assert.match(ids, /events\.error \? <Panel[^]*?ErrorState/);
});

test("notification UI distinguishes unavailable results and gives a retry action", async () => {
  const topbar = await readFile(new URL("../src/components/Topbar.jsx", import.meta.url), "utf8");
  assert.match(topbar, /Notifications unavailable/);
  assert.match(topbar, /onClick=\{notifications\.refetch\}/);
});

test("logs page accurately describes security-event and blockchain records", async () => {
  const logs = await readFile(new URL("../src/pages/SystemLogs.jsx", import.meta.url), "utf8");
  assert.match(logs, /Security-event records and blockchain transaction records/);
  assert.match(logs, /not a general operating-system or gateway log/);
});
