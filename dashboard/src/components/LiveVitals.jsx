import { Activity, Heart, Thermometer } from "lucide-react";
import { useLatestReadings } from "../hooks/useLatestReadings";
import { useNow } from "../hooks/useNow";
import { Badge, Dot, Panel } from "./ui";
import { formatDateTime } from "../utils/format";
import {
  STATE_PRESENTATION,
  deriveLiveState,
  formatAge,
  resolvePollInterval,
} from "../utils/liveVitals";

const POLL_MS = resolvePollInterval(import.meta.env?.VITE_LIVE_POLL_MS);

function Vital({ icon: Icon, label, unit, vital, dim, decimals = 0 }) {
  return (
    <div className="rounded-lg border border-edge/60 bg-raised/30 p-4" data-testid={`vital-${label.toLowerCase()}`}>
      <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-500">
        <Icon className="h-4 w-4" aria-hidden="true" />{label}
      </div>
      {vital ? (
        <>
          <p className={`mt-2 text-4xl font-bold tracking-tight ${dim ? "text-slate-400" : "text-slate-100"}`}>
            {vital.value.toFixed(decimals)}<span className="ml-1 text-base font-medium text-slate-500">{unit}</span>
          </p>
          <p className="mt-1 text-xs text-slate-500">Recorded {formatDateTime(vital.recordedAt)}</p>
        </>
      ) : (
        <>
          <p className="mt-2 text-4xl font-bold tracking-tight text-slate-600">—</p>
          <p className="mt-1 text-xs text-slate-500">No valid value received</p>
        </>
      )}
    </div>
  );
}

/** Latest temperature (°C) and pulse (BPM) with freshness and status. */
export function LiveVitals({ patientId, deviceId }) {
  const { data, error, loading, fetchedAtMs } = useLatestReadings({ patientId, deviceId, intervalMs: POLL_MS });
  const now = useNow(1000);
  const view = deriveLiveState({ data, error, loading, fetchedAtMs, nowMs: now.getTime() });
  const presentation = STATE_PRESENTATION[view.state];
  // On a transient error keep the last good values, clearly marked.
  const lastKnown = view.state === "error" && view.lastKnown ? deriveLiveState({ data, error: null, loading, fetchedAtMs, nowMs: now.getTime() }) : null;
  const shown = view.state === "live" || view.state === "stale" ? view : lastKnown;
  const dim = view.state !== "live";

  return (
    <Panel className="p-5" aria-live="polite">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Activity className="h-5 w-5 text-cyan-300" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-slate-100">Live vitals</h2>
        </div>
        <div className="flex items-center gap-2">
          <Dot tone={view.state === "live" ? "emerald" : view.state === "stale" ? "amber" : "slate"} />
          <Badge tone={presentation.tone}>{presentation.label}</Badge>
        </div>
      </div>

      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <Vital icon={Thermometer} label="Temperature" unit="°C" decimals={1} vital={shown?.temperature} dim={dim} />
        <Vital icon={Heart} label="Pulse" unit="BPM" vital={shown?.heartRate} dim={dim} />
      </div>

      <dl className="mt-4 grid gap-2 text-xs text-slate-500 sm:grid-cols-3">
        <div><dt className="uppercase tracking-wider">Device</dt><dd className="text-slate-300">{shown?.deviceId ?? "—"}</dd></div>
        <div><dt className="uppercase tracking-wider">Last reading</dt><dd className="text-slate-300">{shown ? `${formatDateTime(shown.lastReadingAt)} (${formatAge(shown.ageSeconds)})` : "—"}</dd></div>
        <div><dt className="uppercase tracking-wider">Last update</dt><dd className="text-slate-300">{fetchedAtMs ? formatDateTime(new Date(fetchedAtMs)) : "—"}</dd></div>
      </dl>

      {presentation.message && <p className="mt-3 text-xs text-slate-400" role="status">{presentation.message}</p>}
      {view.state === "error" && lastKnown && <p className="mt-1 text-xs text-amber-300" role="status">Showing the last known values; they may be out of date.</p>}
      <p className="mt-3 text-[11px] text-slate-600">Pulse and temperature are non-clinical indications from a prototype sensor; not for diagnosis.</p>
    </Panel>
  );
}
