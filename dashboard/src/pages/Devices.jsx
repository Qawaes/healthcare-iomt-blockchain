import { Cpu } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getDevices } from "../services/api";
import { DeviceTable } from "../components/DeviceTable";
import { ErrorState, LoadingState, PageHeader, Panel } from "../components/ui";

export default function Devices() {
  const { data, loading, error, refetch } = useApiData(getDevices);
  if (loading) return <Panel className="p-5"><LoadingState message="Loading devices…" /></Panel>;
  if (error) return <Panel className="p-5"><ErrorState title="Devices unavailable" message={error.message} onRetry={refetch} /></Panel>;
  return <div className="space-y-5"><PageHeader icon={Cpu} title="IoMT devices" subtitle="Registered device fleet and authorization" /><DeviceTable devices={data || []} /></div>;
}
