import { ShieldAlert } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getSecurityEvents } from "../services/api";
import { SecurityEventsTable } from "../components/SecurityEventsTable";
import { HardwareAlertsPanel } from "../components/HardwareAlertsPanel";
import { ErrorState, LoadingState, PageHeader, Panel } from "../components/ui";

export default function SecurityEvents() {
  const { data, loading, error, refetch } = useApiData(getSecurityEvents);
  if (loading) return <Panel className="p-5"><LoadingState message="Loading security events…" /></Panel>;
  if (error) return <Panel className="p-5"><ErrorState title="Security events unavailable" message="Security event records could not be loaded." onRetry={refetch} /></Panel>;
  return <div className="space-y-5"><PageHeader icon={ShieldAlert} title="Security events" subtitle="Authentication and intrusion detection history" /><SecurityEventsTable events={data || []} /><HardwareAlertsPanel /></div>;
}
