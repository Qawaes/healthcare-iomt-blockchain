import { Panel } from "./ui";

export function StatCard({ icon: Icon, label, value, subtext, tone = "cyan", decimals }) {
  const tones = {
    emerald: "text-emerald-300 bg-emerald-500/10",
    cyan: "text-cyan-300 bg-cyan-500/10",
    amber: "text-amber-300 bg-amber-500/10",
    red: "text-red-300 bg-red-500/10",
    indigo: "text-indigo-300 bg-indigo-500/10",
  };
  const display = typeof value === "number" && decimals !== undefined ? value.toFixed(decimals) : (value ?? "—");
  return (
    <Panel className="p-5">
      <div className="flex items-start justify-between gap-3">
        <div><p className="text-xs font-medium uppercase tracking-wider text-slate-500">{label}</p><p className="mt-2 text-3xl font-bold tracking-tight text-slate-100">{display}</p>{subtext && <p className="mt-1 text-xs text-slate-500">{subtext}</p>}</div>
        {Icon && <span className={`flex h-10 w-10 items-center justify-center rounded-lg ${tones[tone] || tones.cyan}`}><Icon className="h-5 w-5" /></span>}
      </div>
    </Panel>
  );
}
