import {
  Activity,
  ArrowLeft,
  Blocks,
  FileLock2,
  HeartPulse,
  ShieldAlert,
  Thermometer,
  UserRound,
} from "lucide-react";
import { Link, useParams } from "react-router-dom";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { SecurityEventsTable } from "../components/SecurityEventsTable";
import {
  Badge,
  EmptyState,
  ErrorState,
  HashText,
  LoadingState,
  Panel,
  SectionHeader,
  StatusBadge,
  Table,
  Td,
  Th,
} from "../components/ui";
import { CHART } from "../config/tokens";
import { useApiData } from "../hooks/useApiData";
import { useNow } from "../hooks/useNow";
import { getPatient } from "../services/api";
import {
  readingsWithMeasurement,
  summarizeTemperatures,
} from "../utils/apiData";
import { cn, formatAxisLabel, formatDateTime, formatTemp, timeAgo } from "../utils/format";

function ReadingsTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload;
  return (
    <div className="rounded-lg border border-edge bg-deep/95 px-3 py-2 shadow-xl">
      <p className="text-sm font-semibold text-slate-50">{point.temperature.toFixed(1)} °C</p>
      <p className="text-[11px] text-slate-400">{formatDateTime(point.recorded_at)}</p>
    </div>
  );
}

function HeartRateTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;

  const point = payload[0].payload;

  return (
    <div className="rounded-lg border border-edge bg-deep/95 px-3 py-2 shadow-xl">
      <p className="text-sm font-semibold text-slate-50">
        {point.heart_rate ?? "—"} BPM
      </p>
      <p className="text-[11px] text-slate-400">
        {formatDateTime(point.recorded_at)}
      </p>
    </div>
  );
}

function InfoRow({ label, children }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b border-edge/40 py-2.5 last:border-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-xs font-medium text-slate-200">{children}</dd>
    </div>
  );
}

export default function PatientDetails() {
  const { patientId } = useParams();
  const { data: patient, loading, error, refetch } = useApiData(() => getPatient(patientId), [patientId]);
  const now = useNow(10_000);

  if (loading)
    return (
      <Panel className="p-5">
        <LoadingState message="Loading patient record…" />
      </Panel>
    );
  if (error || !patient)
    return (
      <Panel className="p-5">
        <ErrorState
          title="Patient record unavailable"
          message="The patient record could not be loaded."
          onRetry={refetch}
        />
      </Panel>
    );

  const readings = Array.isArray(patient.readings) ? patient.readings : [];
  const temperatures = readingsWithMeasurement(readings, "temperature");
  const heartRateReadings = readingsWithMeasurement(readings, "heart_rate");
  const temperatureSummary = summarizeTemperatures(readings);
  const lastReading = patient.last_reading && typeof patient.last_reading === "object"
    ? patient.last_reading
    : null;
  const hasLastReading = Boolean(
    lastReading && lastReading.status !== "NO_DATA" && lastReading.recorded_at,
  );
  const events = Array.isArray(patient.events) ? patient.events : [];
  const transactions = Array.isArray(patient.transactions) ? patient.transactions : [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <Link
          to="/patients"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition-colors hover:text-cyan-300"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Patient registry
        </Link>
      </div>

      {/* Identity header — anonymized */}
      <Panel className="bg-grid relative overflow-hidden p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-center gap-4">
            <span className="flex h-12 w-12 items-center justify-center rounded-xl border border-cyan-500/25 bg-cyan-500/10 text-cyan-300">
              <UserRound className="h-6 w-6" aria-hidden="true" />
            </span>
            <div>
              <div className="flex items-center gap-3">
                <h1 className="hash text-2xl font-bold tracking-tight text-slate-50">{patient.patient_id}</h1>
                <StatusBadge status={patient.monitoring_status} pulse={patient.monitoring_status === "ACTIVE"} />
              </div>
              <p className="mt-1 text-xs text-slate-400">
                {patient.ward || "Ward unavailable"} · Admitted {patient.admitted_at ? timeAgo(patient.admitted_at, now) : "date unavailable"} · Authorized staff only
              </p>
            </div>
          </div>
          <Badge tone="cyan" icon={FileLock2}>
            Patient record
          </Badge>
        </div>
      </Panel>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        {/* Monitoring overview */}
        <Panel className="p-5">
          <SectionHeader icon={Activity} title="Monitoring" subtitle="Current session" />
          <dl className="mt-3">
            <InfoRow label="Monitoring status">
              <StatusBadge status={patient.monitoring_status} />
            </InfoRow>
            <InfoRow label="Assigned device">
              <span className="hash text-cyan-300">{patient.assigned_device_id ?? "—"}</span>
            </InfoRow>
            <InfoRow label="Assigned worker">{patient.assigned_worker_id || "—"}</InfoRow>
            <InfoRow label="Last reading">
              {hasLastReading ? (
                <span
                  className={cn(
                    "font-medium",
                    lastReading.status === "ALERT" ? "text-amber-300" : "text-slate-100",
                  )}
                >
                  {formatTemp(lastReading.temperature)} ·{" "}
                  {lastReading.heart_rate ?? "—"} BPM ·{" "}
                  {timeAgo(lastReading.recorded_at, now)}
                </span>
              ) : "No reading available"}
            </InfoRow>
            <InfoRow label="Readings (24 h)">{patient.readings_24h ?? "—"}</InfoRow>
          </dl>
          {patient.alert_note && (
            <p className="mt-3 rounded-lg border border-amber-500/25 bg-amber-500/8 px-3 py-2 text-xs text-amber-200">
              {patient.alert_note}
            </p>
          )}
        </Panel>

        {/* Temperature history */}
        <Panel className="p-5 xl:col-span-2">
          <SectionHeader
            icon={Thermometer}
            title="Temperature History"
            subtitle="Last 24 hours · MLX90614 readings reported by the backend"
            actions={
              temperatureSummary && (
                <div className="flex gap-3 text-xs text-slate-400">
                  <span>Min <span className="font-semibold text-slate-200">{temperatureSummary.min.toFixed(1)}°</span></span>
                  <span>Avg <span className="font-semibold text-slate-200">{temperatureSummary.average.toFixed(1)}°</span></span>
                  <span>Max <span className="font-semibold text-slate-200">{temperatureSummary.max.toFixed(1)}°</span></span>
                </div>
              )
            }
          />
          {!temperatureSummary ? (
            <EmptyState title="No temperature readings" message="No valid numeric temperatures are available." />
          ) : <div className="mt-4 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={temperatures} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <defs>
                  <linearGradient id="patientTemp" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={CHART.sensor} stopOpacity={0.14} />
                    <stop offset="100%" stopColor={CHART.sensor} stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid vertical={false} stroke={CHART.grid} strokeWidth={1} />
                <XAxis dataKey="recorded_at" tickFormatter={formatAxisLabel} tick={{ fill: CHART.axis, fontSize: 11 }} tickLine={false} axisLine={{ stroke: CHART.grid }} minTickGap={48} dy={6} />
                <YAxis domain={["auto", "auto"]} tickCount={5} tick={{ fill: CHART.axis, fontSize: 11 }} tickLine={false} axisLine={false} width={38} tickFormatter={(v) => `${v}°`} />
                <Tooltip content={<ReadingsTooltip />} cursor={{ stroke: CHART.grid }} />
                <Area type="monotone" dataKey="temperature" stroke={CHART.sensor} strokeWidth={2} fill="url(#patientTemp)" dot={false} activeDot={{ r: 4, fill: CHART.sensor, stroke: "#111827", strokeWidth: 2 }} />
              </AreaChart>
            </ResponsiveContainer>
          </div>}
        </Panel>

        {/* Heart rate history */}
          <Panel className="p-5">
            <SectionHeader
              icon={HeartPulse}
              title="Heart Rate Monitoring"
              subtitle="Heart-rate readings reported by the backend"
            />

            {!heartRateReadings.length ? (
              <EmptyState title="No heart-rate readings" message="No valid numeric heart-rate measurements are available." />
            ) : <div className="mt-4 h-64">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                  data={heartRateReadings}
                  margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
                >
                  <defs>
                    <linearGradient id="patientHeartRate" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={CHART.alert} stopOpacity={0.14} />
                      <stop offset="100%" stopColor={CHART.alert} stopOpacity={0.02} />
                    </linearGradient>
                  </defs>

                  <CartesianGrid
                    vertical={false}
                    stroke={CHART.grid}
                    strokeWidth={1}
                  />

                  <XAxis
                    dataKey="recorded_at"
                    tickFormatter={formatAxisLabel}
                    tick={{ fill: CHART.axis, fontSize: 11 }}
                    tickLine={false}
                    axisLine={{ stroke: CHART.grid }}
                    minTickGap={48}
                    dy={6}
                  />

                  <YAxis
                    domain={["auto", "auto"]}
                    tickCount={5}
                    tick={{ fill: CHART.axis, fontSize: 11 }}
                    tickLine={false}
                    axisLine={false}
                    width={42}
                    tickFormatter={(v) => `${v}`}
                  />

                  <Tooltip
                    content={<HeartRateTooltip />}
                    cursor={{ stroke: CHART.grid }}
                  />

                  <Area
                    type="monotone"
                    dataKey="heart_rate"
                    stroke={CHART.alert}
                    strokeWidth={2}
                    fill="url(#patientHeartRate)"
                    dot={false}
                    activeDot={{
                      r: 4,
                      fill: CHART.alert,
                      stroke: "#111827",
                      strokeWidth: 2,
                    }}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>}
          </Panel>

      </div>

      {/* Associated security events */}
      <SecurityEventsTable
        events={events}
        title="Associated Security Events"
        subtitle={`Events linked to ${patient.patient_id}`}
        showViewAll={false}
      />

      {/* Blockchain audit references */}
      <Panel className="p-5">
        <SectionHeader
          icon={Blocks}
          title="Blockchain Audit References"
          subtitle="Transactions that recorded this patient's care events"
          actions={
            <Link to="/blockchain" className="text-xs font-medium text-cyan-400 hover:text-cyan-300">
              Open explorer →
            </Link>
          }
        />
        {transactions.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">No blockchain transactions recorded for this patient yet.</p>
        ) : (
          <div className="mt-2">
            <Table minWidth="min-w-[720px]">
              <thead>
                <tr>
                  <Th>Transaction ID</Th>
                  <Th>Type</Th>
                  <Th>Device</Th>
                  <Th>Actor</Th>
                  <Th>Block</Th>
                  <Th>Hash</Th>
                  <Th>Status</Th>
                </tr>
              </thead>
              <tbody>
                {transactions.map((tx) => (
                  <tr key={tx.transaction_id} className="hover:bg-raised/60">
                    <Td>
                      <HashText value={tx.transaction_id} head={8} tail={4} label="transaction id" />
                    </Td>
                    <Td>
                      <Badge tone="cyan">{tx.transaction_type}</Badge>
                    </Td>
                    <Td className="hash text-xs">{tx.device_id}</Td>
                    <Td className="hash text-xs">{tx.actor_id}</Td>
                    <Td className="hash text-xs text-cyan-300">#{tx.block_index}</Td>
                    <Td>
                      <HashText value={tx.transaction_hash} head={8} tail={4} label="transaction hash" />
                    </Td>
                    <Td>
                      <StatusBadge status={tx.status} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        )}
      </Panel>

      <p className="flex items-center gap-2 text-[11px] text-slate-600">
        <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
        Patient-record authorization is enforced by the backend. Measurements are shown only when returned by the API.
      </p>
    </div>
  );
}
