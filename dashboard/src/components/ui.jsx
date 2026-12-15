import { RefreshCw } from "lucide-react";
import { cn, formatHash } from "../utils/format";
import { STATUS_TONES } from "../config/tokens";

export function Panel({ className, children, ...props }) {
  return <section className={cn("rounded-xl border border-edge/60 bg-panel", className)} {...props}>{children}</section>;
}

export function PageHeader({ title, subtitle, actions, icon: Icon }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex items-start gap-3">
        {Icon && <span className="flex h-10 w-10 items-center justify-center rounded-lg border border-cyan-500/20 bg-cyan-500/10 text-cyan-300"><Icon className="h-5 w-5" /></span>}
        <div><h1 className="text-xl font-semibold text-slate-100">{title}</h1>{subtitle && <p className="mt-1 text-sm text-slate-400">{subtitle}</p>}</div>
      </div>
      {actions}
    </div>
  );
}

export function SectionHeader({ icon: Icon, title, subtitle, actions }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-3">
        {Icon && <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-raised text-cyan-300"><Icon className="h-4 w-4" /></span>}
        <div><h2 className="text-sm font-semibold text-slate-100">{title}</h2>{subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}</div>
      </div>{actions}
    </div>
  );
}

export function Badge({ children, tone = "slate", icon: Icon, pulse = false, className }) {
  const tones = {
    emerald: "border-emerald-500/20 bg-emerald-500/10 text-emerald-300",
    amber: "border-amber-500/20 bg-amber-500/10 text-amber-300",
    red: "border-red-500/20 bg-red-500/10 text-red-300",
    cyan: "border-cyan-500/20 bg-cyan-500/10 text-cyan-300",
    indigo: "border-indigo-500/20 bg-indigo-500/10 text-indigo-300",
    slate: "border-slate-500/20 bg-slate-500/10 text-slate-300",
  };
  return <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium", tones[tone] || tones.slate, pulse && "animate-pulse", className)}>{Icon && <Icon className="h-3 w-3" />}{children}</span>;
}

export function StatusBadge({ status, pulse = false }) {
  return <Badge tone={STATUS_TONES[String(status || "").toUpperCase()] || "slate"} pulse={pulse}>{status || "UNKNOWN"}</Badge>;
}

export function Dot({ tone = "emerald" }) {
  const tones = { emerald: "bg-emerald-400", amber: "bg-amber-400", red: "bg-red-400", cyan: "bg-cyan-400", slate: "bg-slate-500" };
  return <span className={cn("inline-block h-2 w-2 rounded-full", tones[tone] || tones.slate)} />;
}

export function LoadingState({ message = "Loading…" }) {
  return <div className="flex items-center justify-center gap-2 py-10 text-sm text-slate-400"><RefreshCw className="h-4 w-4 animate-spin" />{message}</div>;
}

export function ErrorState({ title = "Unable to load data", message, onRetry }) {
  return <div className="py-8 text-center"><p className="font-medium text-red-300">{title}</p><p className="mt-1 text-sm text-slate-500">{message}</p>{onRetry && <button type="button" onClick={onRetry} className="mt-4 rounded-lg border border-edge px-3 py-2 text-xs text-slate-300">Retry</button>}</div>;
}

export function EmptyState({ title = "No data", message = "No records are available." }) {
  return <div className="py-8 text-center"><p className="text-sm font-medium text-slate-300">{title}</p><p className="mt-1 text-xs text-slate-500">{message}</p></div>;
}

export function HashText({ value, className }) {
  return <span className={cn("hash text-slate-300", className)} title={value || ""}>{formatHash(value)}</span>;
}

export function Meter({ value = 0, tone = "cyan" }) {
  const safe = Math.max(0, Math.min(100, Number(value) || 0));
  const tones = { cyan: "bg-cyan-400", emerald: "bg-emerald-400", amber: "bg-amber-400", red: "bg-red-400" };
  return <div className="h-1.5 w-full overflow-hidden rounded-full bg-raised"><div className={cn("h-full rounded-full", tones[tone])} style={{ width: `${safe}%` }} /></div>;
}

export function Table({ children, className }) {
  return <div className={cn("overflow-x-auto", className)}><table className="w-full border-collapse text-left">{children}</table></div>;
}
export function Th({ children, className }) { return <th className={cn("border-b border-edge/60 px-3 py-2 text-[11px] font-medium uppercase tracking-wider text-slate-500", className)}>{children}</th>; }
export function Td({ children, className }) { return <td className={cn("border-b border-edge/40 px-3 py-3 text-sm text-slate-300", className)}>{children}</td>; }
export function Tr({ children, className }) { return <tr className={cn("hover:bg-raised/40", className)}>{children}</tr>; }

export function Select({ children, className, ...props }) {
  return (
    <select
      className={cn("rounded-lg border border-edge bg-raised px-2.5 py-2 text-xs text-slate-300", className)}
      {...props}
    >
      {children}
    </select>
  );
}
