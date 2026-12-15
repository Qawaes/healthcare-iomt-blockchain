import { useMemo } from "react";
import { Database, MonitorCog, Server } from "lucide-react";
import {
  Badge,
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
  Panel,
  SectionHeader,
} from "../components/ui";
import { useApiData } from "../hooks/useApiData";
import { apiUrl, getSystemHealth } from "../services/api";
import { healthServiceDisplay, requestState } from "../utils/apiData";

export default function Settings() {
  const { data, loading, error, refetch } = useApiData(getSystemHealth);
  const services = useMemo(() => Array.isArray(data) ? data : [], [data]);
  const state = requestState({ data, loading, error });
  const apiResponded = !loading && !error;

  return (
    <div className="space-y-5">
      <PageHeader
        title="System Status"
        description="Status reports returned by the FastAPI health endpoint. A report is not an independent hardware or security verification."
      />

      <Panel className="p-5">
        <SectionHeader
          icon={MonitorCog}
          title="API connectivity and reported services"
          subtitle="Health endpoint responses are shown as reported by the backend."
        />
        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          <StatusCard
            icon={Server}
            title="Backend API"
            status={state === "loading" ? "Checking" : state === "error" ? "Unavailable" : apiResponded ? "Endpoint responded" : "Unavailable"}
            detail={error ? "The health endpoint request failed." : "Configured endpoint; connectivity reflects this request only."}
            value={apiUrl}
            tone={error ? "red" : apiResponded ? "emerald" : "slate"}
          />

          {state === "loading" ? (
            <div className="md:col-span-2 xl:col-span-2"><LoadingState message="Loading service status reports…" /></div>
          ) : state === "error" ? (
            <div className="md:col-span-2 xl:col-span-2">
              <ErrorState
                title="Service status unavailable"
                message="The health endpoint could not be read."
                onRetry={refetch}
              />
            </div>
          ) : state === "empty" || !services.length ? (
            <div className="md:col-span-2 xl:col-span-2">
              <EmptyState title="No service status available" message="The health endpoint did not return a usable service list." />
            </div>
          ) : services.map((service, index) => (
            <HealthServiceCard key={service.service ?? `service-${index}`} service={service} />
          ))}
        </div>
      </Panel>

      <Panel className="p-5">
        <SectionHeader
          icon={Database}
          title="Interpretation"
          subtitle="The dashboard does not independently verify internal service health or IoMT hardware."
        />
        <ul className="mt-4 space-y-2 text-sm text-slate-400">
          <li>Backend API connectivity means only that this authenticated health request received a response.</li>
          <li>Service status strings and latency values are displayed as backend-reported values; most are configured constants.</li>
          <li>IoMT Gateway status must be configured and live device telemetry must be independently established before claiming hardware connectivity.</li>
        </ul>
      </Panel>
    </div>
  );
}

function StatusCard({ icon: Icon, title, status, detail, value, tone = "slate" }) {
  return (
    <article className="rounded-xl border border-edge/60 bg-raised/40 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-500/20 bg-cyan-500/10 text-cyan-300">
            <Icon className="h-4 w-4" aria-hidden="true" />
          </span>
          <h3 className="text-sm font-medium text-slate-200">{title}</h3>
        </div>
        <Badge tone={tone}>{status}</Badge>
      </div>
      <p className="mt-3 break-all text-xs text-slate-400">{detail}</p>
      {value && <p className="mt-2 break-all text-[11px] text-slate-500">{value}</p>}
    </article>
  );
}

function HealthServiceCard({ service }) {
  const display = healthServiceDisplay(service);
  return (
    <StatusCard
      title={service?.service || "Unnamed service"}
      status={display.status}
      detail={display.detail}
      value={display.latency ? `Latency: ${display.latency}` : null}
      tone={display.tone}
      icon={Server}
    />
  );
}
