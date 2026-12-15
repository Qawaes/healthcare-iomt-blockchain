import { useState } from "react";
import { Activity, AlertTriangle, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getIdsStats, getSecurityActivity, getSecurityEvents } from "../services/api";
import { ThreatPanel } from "../components/ThreatPanel";
import { SecurityActivityChart } from "../components/SecurityActivityChart";
import { SecurityEventsTable } from "../components/SecurityEventsTable";
import { StatCard } from "../components/StatCard";
import { Badge, ErrorState, LoadingState, Panel, SectionHeader } from "../components/ui";

export default function IDS() {
  const [range, setRange] = useState("24h");
  const ids = useApiData(getIdsStats);
  const activity = useApiData(() => getSecurityActivity(range), [range]);
  const events = useApiData(getSecurityEvents);
  const loading = ids.loading || activity.loading || events.loading;

  const refresh = () => {
    ids.refetch();
    activity.refetch();
    events.refetch();
  };

  if (ids.loading && !ids.data) {
    return <Panel className="p-5"><LoadingState message="Loading IDS statistics…" /></Panel>;
  }
  if (ids.error && !ids.data) {
    return (
      <Panel className="p-5">
        <ErrorState
          title="IDS statistics unavailable"
          message="The backend IDS summary could not be loaded."
          onRetry={ids.refetch}
        />
      </Panel>
    );
  }

  const stats = ids.data ?? {};
  const metrics = stats.metrics && typeof stats.metrics === "object" ? stats.metrics : {};
  const eventRecords = Array.isArray(events.data) ? events.data : [];
  const failedEvents = eventRecords.filter((event) => event.status === "FAILED");
  const successfulEvents = eventRecords.filter((event) => event.status === "SUCCESS");

  return (
    <main className="space-y-6 p-4 sm:p-6">
      <SectionHeader
        icon={ShieldAlert}
        title="Intrusion Detection System"
        subtitle="Backend-reported event-derived statistics; these do not establish overall system security."
        actions={
          <div className="flex items-center gap-2">
            <Badge tone={stats.threat_level === "LOW" ? "emerald" : stats.threat_level === "MEDIUM" ? "amber" : "red"}>
              Event-derived threat level: {stats.threat_level ?? "UNKNOWN"}
            </Badge>
            <button
              type="button"
              onClick={refresh}
              className="inline-flex items-center gap-2 rounded-lg border border-edge bg-raised px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-cyan-500/30 hover:text-cyan-300"
              title="Refresh IDS data"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        }
      />

      {ids.error && (
        <Panel className="p-4">
          <ErrorState title="IDS statistics refresh failed" message="The displayed statistics may be stale." onRetry={ids.refetch} />
        </Panel>
      )}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          icon={ShieldCheck}
          label="Event-derived security score"
          value={stats.security_score}
          subtext="Backend-reported score from recorded events"
          tone="emerald"
          decimals={0}
        />
        <StatCard
          icon={AlertTriangle}
          label="Failed event records"
          value={events.loading || events.error ? "—" : failedEvents.length}
          subtext="Counts from separately loaded event records"
          tone="amber"
        />
        <StatCard
          icon={Activity}
          label="Event records returned"
          value={events.loading || events.error ? "—" : eventRecords.length}
          subtext="Patient-bearing records; independently authorized by the API"
          tone="cyan"
        />
        <StatCard
          icon={ShieldAlert}
          label="Suspicious activity metric"
          value={metrics.suspicious_activity}
          subtext="Backend-reported event-derived metric"
          tone="indigo"
        />
      </section>

      <ThreatPanel stats={stats} />

      <section>
        {activity.loading ? <Panel className="p-5"><LoadingState message="Loading security activity…" /></Panel>
          : activity.error ? <Panel className="p-5"><ErrorState title="Security activity unavailable" message="Activity buckets could not be loaded." onRetry={activity.refetch} /></Panel>
            : <SecurityActivityChart data={Array.isArray(activity.data) ? activity.data : []} range={range} onRangeChange={setRange} />}
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        {events.loading ? <Panel className="p-5"><LoadingState message="Loading event records…" /></Panel>
          : events.error ? <Panel className="p-5"><ErrorState title="Event statistics unavailable" message="Event counts could not be loaded." onRetry={events.refetch} /></Panel>
            : (
              <>
                <EventCountPanel
                  title="Successful events"
                  count={successfulEvents.length}
                  total={eventRecords.length}
                  tone="emerald"
                  icon={ShieldCheck}
                />
                <EventCountPanel
                  title="Failed / threat events"
                  count={failedEvents.length}
                  total={eventRecords.length}
                  tone="red"
                  icon={AlertTriangle}
                />
              </>
            )}
      </section>

      <section>
        <SectionHeader
          icon={ShieldAlert}
          title="Patient-bearing security event records"
          subtitle="This record list is separate from the aggregate IDS metrics and remains backend-authorized."
        />
        <div className="mt-3">
          {events.loading ? <Panel className="p-5"><LoadingState message="Loading security event records…" /></Panel>
            : events.error ? <Panel className="p-5"><ErrorState title="Security event records unavailable" message="Records could not be loaded." onRetry={events.refetch} /></Panel>
              : <SecurityEventsTable events={eventRecords} />}
        </div>
      </section>
    </main>
  );
}

function EventCountPanel({ title, count, total, tone, icon: Icon }) {
  const color = tone === "red" ? "text-red-400" : "text-emerald-400";
  const barColor = tone === "red" ? "bg-red-500/70" : "bg-emerald-500/70";
  const percentage = total > 0 ? Math.round((count / total) * 100) : 0;
  return (
    <Panel className="p-5">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500">{title}</p>
          <p className={`mt-2 text-3xl font-bold tracking-tight ${color}`}>{count}</p>
        </div>
        <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${tone === "red" ? "bg-red-500/10" : "bg-emerald-500/10"}`}>
          <Icon className={`h-5 w-5 ${color}`} />
        </div>
      </div>
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-raised">
        <div className={`h-full ${barColor}`} style={{ width: `${percentage}%` }} />
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {total ? `${percentage}% of returned event records` : "No event records returned"}
      </p>
    </Panel>
  );
}
