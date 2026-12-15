// Pure helpers for the live temperature / pulse panel. No React, no I/O, so
// they can be unit-tested with `node --test`.

export const DEFAULT_POLL_MS = 5000;
export const MIN_POLL_MS = 2000;

/** Polling interval from VITE_LIVE_POLL_MS, clamped to a sane minimum. */
export function resolvePollInterval(raw, fallback = DEFAULT_POLL_MS) {
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0) return fallback;
  return Math.max(MIN_POLL_MS, Math.round(value));
}

function toMillis(value) {
  if (!value) return null;
  const ms = new Date(value).getTime();
  return Number.isFinite(ms) ? ms : null;
}

/**
 * Age of the newest reading in seconds. Uses the SERVER clock (server_time
 * minus recorded time) plus the time elapsed since the response arrived, so
 * a wrong browser clock cannot make old data look fresh.
 */
export function readingAgeSeconds(data, fetchedAtMs, nowMs) {
  const recorded = toMillis(data?.last_reading_at);
  const server = toMillis(data?.server_time);
  if (recorded === null || server === null || !Number.isFinite(fetchedAtMs)) return null;
  const atFetch = Math.max(0, server - recorded) / 1000;
  const sinceFetch = Math.max(0, nowMs - fetchedAtMs) / 1000;
  return atFetch + sinceFetch;
}

/** Only finite numbers inside the documented plausible range are displayed. */
export function validVital(entry, { min, max }) {
  const value = entry?.value;
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  if (value < min || value > max) return null;
  const recorded = toMillis(entry?.recorded_at);
  return { value, recordedAt: entry.recorded_at, recordedAtMs: recorded };
}

export const TEMPERATURE_RANGE = { min: 20, max: 45 };
export const HEART_RATE_RANGE = { min: 25, max: 250 };

/**
 * Collapse the request state into exactly one display state.
 *   loading | session_expired | forbidden | error | integrity_error |
 *   no_data | stale | live
 * `hasData` lets a transient network error keep showing the last good values
 * (clearly labelled) instead of blanking the panel.
 */
export function deriveLiveState({ data, error, loading, fetchedAtMs, nowMs }) {
  if (error) {
    if (error.status === 401) return { state: "session_expired" };
    if (error.status === 403) return { state: "forbidden" };
    return { state: "error", lastKnown: Boolean(data) };
  }
  if (!data) return { state: loading ? "loading" : "no_data" };
  if (data.status === "integrity_error") return { state: "integrity_error" };

  const temperature = validVital(data.temperature, TEMPERATURE_RANGE);
  const heartRate = validVital(data.heart_rate, HEART_RATE_RANGE);
  if (data.status === "no_data" || (!temperature && !heartRate)) {
    return { state: "no_data" };
  }

  const ageSeconds = readingAgeSeconds(data, fetchedAtMs, nowMs);
  const staleAfter = Number.isFinite(data.stale_after_seconds) ? data.stale_after_seconds : 30;
  const stale = ageSeconds === null || ageSeconds > staleAfter;
  return {
    state: stale ? "stale" : "live",
    ageSeconds,
    temperature,
    heartRate,
    deviceId: data.device_id ?? null,
    lastReadingAt: data.last_reading_at ?? null,
  };
}

export const STATE_PRESENTATION = {
  loading: { label: "Loading", tone: "slate", message: "Loading the latest readings…" },
  live: { label: "Live", tone: "emerald", message: null },
  stale: { label: "Stale", tone: "amber", message: "No new reading recently. Values shown are the last recorded ones." },
  no_data: { label: "No data", tone: "slate", message: "No valid reading has been received yet." },
  error: { label: "Unavailable", tone: "red", message: "The backend could not be reached. Retrying automatically." },
  forbidden: { label: "Restricted", tone: "amber", message: "Your role is not permitted to view patient readings." },
  session_expired: { label: "Signed out", tone: "amber", message: "Your session has expired. Sign in again." },
  integrity_error: { label: "Integrity error", tone: "red", message: "A stored reading failed verification and is not displayed." },
};

export function formatAge(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const s = Math.floor(seconds);
  if (s < 60) return `${s}s ago`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h ago` : `${Math.floor(h / 24)}d ago`;
}
