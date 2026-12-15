import { useEffect, useRef, useState } from "react";
import { getLatestReadings } from "../services/api";

/**
 * Polls /sensor-readings/latest.
 *  - A new request starts only after the previous one finished (no overlap).
 *  - The timer is cleared on unmount; late responses are ignored.
 *  - Polling stops on 401/403 (expired session / role not permitted) instead
 *    of hammering the backend.
 *  - Transient errors keep the last good data so the panel can say
 *    "unavailable, showing last known values".
 */
export function useLatestReadings({ patientId, deviceId, intervalMs }) {
  const [state, setState] = useState({ data: null, error: null, loading: true, fetchedAtMs: null });
  const timerRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    setState({ data: null, error: null, loading: true, fetchedAtMs: null });

    const schedule = (delay) => {
      if (cancelled) return;
      timerRef.current = window.setTimeout(tick, delay);
    };

    async function tick() {
      try {
        const data = await getLatestReadings({ patientId, deviceId });
        if (cancelled) return;
        setState({ data, error: null, loading: false, fetchedAtMs: Date.now() });
        schedule(intervalMs);
      } catch (caught) {
        if (cancelled) return;
        const error = caught instanceof Error ? caught : new Error("Request failed");
        setState((previous) => ({ ...previous, error, loading: false }));
        if (error.status === 401 || error.status === 403) return;
        schedule(intervalMs);
      }
    }

    tick();
    return () => {
      cancelled = true;
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      timerRef.current = null;
    };
  }, [patientId, deviceId, intervalMs]);

  return state;
}
