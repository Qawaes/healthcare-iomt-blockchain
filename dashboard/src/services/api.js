import {
  clearSession,
  expireSession,
  getSessionSnapshot,
} from "../auth/session.js";

export const apiUrl = (import.meta.env?.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message, status = null, detail = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, options = {}) {
  const { auth = true, ...fetchOptions } = options;
  const headers = {
    "Content-Type": "application/json",
    ...(fetchOptions.headers || {}),
  };
  if (auth) {
    const session = getSessionSnapshot();
    if (!session.accessToken || session.expiresAt <= Date.now()) {
      if (session.accessToken) expireSession();
      throw new ApiError("Your session has expired. Sign in again.", 401);
    }
    headers.Authorization = `Bearer ${session.accessToken}`;
  }

  let response;
  try {
    response = await fetch(`${apiUrl}${path}`, {
      ...fetchOptions,
      headers,
    });
  } catch {
    throw new ApiError("Unable to reach the backend API. Check that the FastAPI server is running.");
  }

  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      throw new ApiError("The backend returned a non-JSON response.", response.status);
    }
  }

  if (!response.ok) {
    const detail = payload?.detail ?? payload?.message;
    if (auth && response.status === 401) clearSession();
    throw new ApiError(detail || `Request failed with HTTP ${response.status}.`, response.status, detail);
  }
  return payload;
}

export const login = (username, password) => request("/auth/login", {
  method: "POST",
  body: JSON.stringify({ username, password }),
  auth: false,
});
export const verifyTotp = (challengeToken, code) => request("/auth/totp/verify", {
  method: "POST",
  body: JSON.stringify({ challenge_token: challengeToken, code }),
  auth: false,
});

export const getDashboardSummary = () => request("/dashboard/summary");
export const getPatients = () => request("/patients");
export const getPatient = (patientId) => request(`/patients/${encodeURIComponent(patientId)}`);
export const getWorkers = () => request("/healthcare-workers");
export const getDevices = () => request("/devices");
export const getSensorReadings = (deviceId) => request(`/sensor-readings${deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : ""}`);
export const getSecurityEvents = () => request("/security-events");
export const getBlockchainStatus = () => request("/blockchain/status");
export const getBlockchainTransactions = (limit = 8) => request(`/blockchain/transactions?limit=${limit}`);
export const getIdsStats = () => request("/ids/stats");
export const getSecurityActivity = (range = "24h") => request(`/security-activity?range=${encodeURIComponent(range)}`);
export const getSystemHealth = () => request("/system/health");
export const getSystemLogs = (limit = 100) => request(`/system/logs?limit=${limit}`);
export const getNotifications = () => request("/notifications");
export const getLatestReadings = ({ patientId, deviceId } = {}) => {
  const params = new URLSearchParams();
  if (patientId) params.set("patient_id", patientId);
  if (deviceId) params.set("device_id", deviceId);
  const query = params.toString();
  return request(`/sensor-readings/latest${query ? `?${query}` : ""}`);
};
export const getHardwareAlerts = (limit = 50) => request(`/hardware-alerts?limit=${limit}`);
export const verifyHardwareAlertChain = () => request("/hardware-alerts/verify");
