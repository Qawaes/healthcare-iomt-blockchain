import { Stethoscope } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getWorkers } from "../services/api";
import { formatDateTime } from "../utils/format";
import { Badge, EmptyState, ErrorState, LoadingState, PageHeader, Panel, Table, Td, Th, Tr } from "../components/ui";

export default function HealthcareWorkers() {
  const { data, loading, error, refetch } = useApiData(getWorkers);
  if (loading) return <Panel className="p-5"><LoadingState message="Loading healthcare workers…" /></Panel>;
  if (error) return <Panel className="p-5"><ErrorState title="Workers unavailable" message={error.message} onRetry={refetch} /></Panel>;
  return <div className="space-y-5"><PageHeader icon={Stethoscope} title="Healthcare workers" subtitle="Registered identities and authorization status" /><Panel>{!data?.length ? <EmptyState title="No workers" /> : <Table><thead><tr><Th>Actor ID</Th><Th>Role</Th><Th>Authorization</Th><Th>Registered</Th></tr></thead><tbody>{data.map((worker) => <Tr key={worker.actor_id}><Td>{worker.actor_id}</Td><Td>{worker.role}</Td><Td><Badge tone={worker.authorized ? "emerald" : "red"}>{worker.authorized ? "AUTHORIZED" : "DENIED"}</Badge></Td><Td>{formatDateTime(worker.created_at)}</Td></Tr>)}</tbody></Table>}</Panel></div>;
}
