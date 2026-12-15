export function selectAlertPatients(patients) {
  if (!Array.isArray(patients)) return [];
  return patients.filter((patient) => patient?.monitoring_status === "ALERT");
}

export function deviceAuthorization(device) {
  if (typeof device?.authorized !== "boolean") {
    return { label: "Unavailable", tone: "slate" };
  }
  return device.authorized
    ? { label: "Authorized", tone: "emerald" }
    : { label: "Not authorized", tone: "red" };
}

export function securityEventTimestamp(event) {
  return event?.timestamp ?? null;
}

export function numericMeasurement(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function readingsWithMeasurement(readings, field) {
  if (!Array.isArray(readings)) return [];
  return readings.filter((reading) => numericMeasurement(reading?.[field]) !== null);
}

export function summarizeTemperatures(readings) {
  const values = readingsWithMeasurement(readings, "temperature")
    .map((reading) => reading.temperature);
  if (!values.length) return null;
  return {
    min: Math.min(...values),
    average: values.reduce((sum, value) => sum + value, 0) / values.length,
    max: Math.max(...values),
  };
}

export function requestState({ loading, error, data }) {
  if (loading) return "loading";
  if (error) return "error";
  if (data === null || data === undefined) return "unavailable";
  if (Array.isArray(data) && data.length === 0) return "empty";
  return "ready";
}

export function visibleNotifications(notifications) {
  if (!Array.isArray(notifications)) return [];
  return notifications.filter((notification) => notification?.id !== "system-healthy");
}

export function healthServiceDisplay(service) {
  if (!service || typeof service !== "object") {
    return { status: "Unavailable", detail: "No status was reported.", tone: "slate" };
  }
  const reportedStatus = typeof service.status === "string" ? service.status : "UNKNOWN";
  const isGatewayNotConfigured = service.service === "IoMT Gateway"
    && reportedStatus === "NOT_CONFIGURED";
  if (isGatewayNotConfigured) {
    return {
      status: "Not configured",
      detail: service.detail || "No hardware gateway service is registered.",
      tone: "amber",
      latency: null,
    };
  }
  return {
    status: `API-reported: ${reportedStatus}`,
    detail: service.detail || "No additional status detail was reported.",
    tone: reportedStatus === "UNHEALTHY" ? "red" : "slate",
    latency: Number.isFinite(service.latency_ms)
      ? `${service.latency_ms} ms (reported; not independently measured)`
      : "Unavailable",
  };
}
