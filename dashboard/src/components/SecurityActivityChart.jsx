import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Panel, SectionHeader, EmptyState } from "./ui";

export function SecurityActivityChart({ data, range, onRangeChange }) {
  return (
    <Panel className="p-5">
      <SectionHeader title="Security activity" subtitle="Event buckets for the selected time range" actions={
        <select value={range} onChange={(event) => onRangeChange(event.target.value)} className="rounded-lg border border-edge bg-raised px-2 py-1.5 text-xs text-slate-300" aria-label="Security activity time range">
          <option value="24h">24 hours</option><option value="7d">7 days</option><option value="30d">30 days</option>
        </select>
      } />
      {!data?.length ? <EmptyState title="No activity data" message="Security events have not been recorded for this range." /> : (
        <div className="mt-4 h-72">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -20 }}>
              <defs><linearGradient id="failed" x1="0" y1="0" x2="0" y2="1"><stop offset="5%" stopColor="#f87171" stopOpacity={0.35}/><stop offset="95%" stopColor="#f87171" stopOpacity={0}/></linearGradient></defs>
              <CartesianGrid stroke="#26384d" strokeDasharray="3 3" />
              <XAxis dataKey="label" tick={{ fill: "#64748b", fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fill: "#64748b", fontSize: 11 }} />
              <Tooltip contentStyle={{ background: "#0b1628", border: "1px solid #26384d", borderRadius: 8 }} />
              <Area type="monotone" dataKey="security_alerts" name="Security alerts" stroke="#f87171" fill="url(#failed)" />
              <Area type="monotone" dataKey="sensor_events" name="Sensor events" stroke="#22d3ee" fillOpacity={0} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}
