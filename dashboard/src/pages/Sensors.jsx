import { Activity } from "lucide-react";
import { LiveVitals } from "../components/LiveVitals";
import { useApiData } from "../hooks/useApiData";
import { getSensorReadings } from "../services/api";
import { formatDateTime, formatTemp } from "../utils/format";
import { EmptyState, ErrorState, LoadingState, PageHeader, Panel, Table, Td, Th, Tr } from "../components/ui";

export default function Sensors() {
  const { data, loading, error, refetch } = useApiData(getSensorReadings);
  if (loading) return <Panel className="p-5"><LoadingState message="Loading sensor readings…" /></Panel>;
  if (error) return <Panel className="p-5"><ErrorState title="Sensor data unavailable" message="Sensor readings could not be loaded." onRetry={refetch} /></Panel>;
  return <div className="space-y-5"><PageHeader icon={Activity} title="Sensor monitoring" subtitle="Recent readings received by the FastAPI backend" /><LiveVitals /><Panel>{!data?.length ? <EmptyState title="No sensor readings" /> : <Table><thead><tr><Th>Recorded</Th><Th>Patient</Th><Th>Device</Th><Th>Temperature</Th><Th>Heart rate</Th></tr></thead><tbody>{data.map((reading) => <Tr key={reading.id}><Td>{formatDateTime(reading.recorded_at)}</Td><Td>{reading.patient_id}</Td><Td>{reading.device_id}</Td><Td>{formatTemp(reading.temperature)}</Td><Td>{reading.heart_rate ?? "—"} BPM</Td></Tr>)}</tbody></Table>}</Panel></div>;
}
