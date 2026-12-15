import { Link } from "react-router-dom";
import { Users } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getPatients } from "../services/api";
import { formatDateTime, formatTemp } from "../utils/format";
import { Badge, EmptyState, ErrorState, LoadingState, PageHeader, Panel, StatusBadge, Table, Td, Th, Tr } from "../components/ui";

export default function Patients() {
  const { data, loading, error, refetch } = useApiData(getPatients);
  if (loading) return <Panel className="p-5"><LoadingState message="Loading patients…" /></Panel>;
  if (error) return <Panel className="p-5"><ErrorState title="Patient registry unavailable" message="Patient records could not be loaded." onRetry={refetch} /></Panel>;
  return (
    <div className="space-y-5">
      <PageHeader icon={Users} title="Patient registry" subtitle="Registered patients and latest monitoring status" />
      <Panel>
        {!data?.length ? <EmptyState title="No patients" message="No patient records are registered." /> : (
          <Table><thead><tr><Th>Patient</Th><Th>Status</Th><Th>Device</Th><Th>Latest temperature</Th><Th>Last activity</Th></tr></thead><tbody>
            {data.map((patient) => <Tr key={patient.patient_id}><Td><Link className="font-medium text-cyan-300 hover:text-cyan-200" to={`/patients/${encodeURIComponent(patient.patient_id)}`}>{patient.patient_id}</Link></Td><Td><StatusBadge status={patient.monitoring_status} /></Td><Td>{patient.assigned_device_id || "—"}</Td><Td>{formatTemp(patient.last_reading?.temperature)}</Td><Td>{formatDateTime(patient.last_activity)}</Td></Tr>)}
          </tbody></Table>
        )}
      </Panel>
    </div>
  );
}
