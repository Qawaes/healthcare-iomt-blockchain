import { ShieldAlert } from "lucide-react";
import { Panel, SectionHeader } from "./ui";

export function ThreatPanel({ stats }) {
  const metrics = stats?.metrics && typeof stats.metrics === "object" ? stats.metrics : {};
  return (
    <Panel className="p-5">
      <SectionHeader icon={ShieldAlert} title="Threat overview" subtitle="Backend-reported metrics derived from recorded security events; not a whole-system status." />
      {Object.keys(metrics).length ? (
        <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Object.entries(metrics).map(([key, value]) => (
          <div key={key} className="rounded-lg border border-edge/50 bg-raised/40 p-4">
            <p className="text-xs capitalize text-slate-500">{key.replaceAll("_", " ")}</p>
            <p className="mt-2 text-2xl font-semibold text-slate-100">{value ?? "—"}</p>
          </div>
        ))}
        </div>
      ) : <p className="mt-4 text-sm text-slate-500">No IDS metrics were reported.</p>}
    </Panel>
  );
}
