import { AlertTriangle, BedDouble, HeartPulse, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { cn } from "../utils/format";
import { Badge, ErrorState, LoadingState, Panel, SectionHeader } from "./ui";

function MiniStat({ icon: Icon, label, value, tone }) {
  return (
    <div className="rounded-lg border border-edge/50 bg-raised/40 px-3.5 py-3">
      <div className="flex items-center gap-2 text-slate-400">
        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
        <p className="text-[11px] font-medium">{label}</p>
      </div>

      <p
        className={cn(
          "mt-1.5 text-2xl font-bold tracking-tight",
          tone ?? "text-slate-50"
        )}
      >
        {value}
      </p>
    </div>
  );
}

/** Anonymized patient monitoring summary (no PII on the dashboard). */
export function PatientSummary({
  summary = {},
  alertPatients = [],
  alertPatientsLoading = false,
  alertPatientsError = null,
  onRetryAlertPatients,
  className,
}) {
  const {
    total,
    active_monitoring,
    normal_readings,
    alerts,
  } = summary;

  return (
    <Panel className={cn("flex flex-col p-5", className)}>
      <SectionHeader
        icon={Users}
        title="Patient Overview"
        subtitle="Anonymized monitoring status"
        actions={
          <Link
            to="/patients"
            className="text-xs font-medium text-cyan-400 transition-colors hover:text-cyan-300"
          >
            All patients →
          </Link>
        }
      />

      <div className="mt-4 grid grid-cols-2 gap-3 xl:grid-cols-4">
        <MiniStat
          icon={Users}
          label="Total patients"
          value={total ?? "—"}
        />

        <MiniStat
          icon={HeartPulse}
          label="Active monitoring"
          value={active_monitoring ?? "—"}
          tone="text-cyan-300"
        />

        <MiniStat
          icon={BedDouble}
          label="Normal readings"
          value={normal_readings ?? "—"}
          tone="text-emerald-400"
        />

        <MiniStat
          icon={AlertTriangle}
          label="Alerts"
          value={alerts ?? "—"}
          tone="text-amber-400"
        />
      </div>

      {alertPatientsLoading ? (
        <LoadingState message="Loading patient alert status…" />
      ) : alertPatientsError ? (
        <ErrorState
          title="Patient alert status unavailable"
          message="The patient list could not be loaded."
          onRetry={onRetryAlertPatients}
        />
      ) : alertPatients.length > 0 ? (
        <ul className="mt-4 space-y-1.5">
          {alertPatients.map((p) => (
            <li key={p.patient_id}>
              <Link
                to={`/patients/${p.patient_id}`}
                className="flex items-center gap-3 rounded-lg border border-amber-500/15 bg-amber-500/5 px-3 py-2 transition-colors hover:border-amber-500/40 hover:bg-amber-500/10"
              >
                <AlertTriangle
                  className="h-4 w-4 shrink-0 text-amber-400"
                  aria-hidden="true"
                />

                <div className="min-w-0 flex-1">
                  <p className="hash text-xs font-medium text-slate-100">
                    {p.patient_id}
                  </p>

                  <p className="truncate text-[11px] text-slate-400">
                    {p.alert_note ?? "Monitoring status reported as alert"}
                  </p>
                </div>

                <Badge tone="amber">ALERT</Badge>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}

      <p className="mt-4 text-[11px] leading-relaxed text-slate-500">
        Counts and alert statuses reflect fields returned by the patient and dashboard APIs.
      </p>

    </Panel>
  );
}