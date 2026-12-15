import { ShieldAlert } from "lucide-react";
import { securityEventTimestamp } from "../utils/apiData";
import { formatDateTime } from "../utils/format";
import { Badge, EmptyState, HashText, Panel, Table, Td, Th, Tr } from "./ui";

export function SecurityEventsTable({
  events = [],
  compact = false,
  title = "No security events",
  subtitle = "No matching events have been recorded.",
}) {
  if (!events.length) return <Panel className="p-5"><EmptyState title={title} message={subtitle} /></Panel>;
  return (
    <Table>
      <thead><tr><Th>Event</Th><Th>Status</Th><Th>Actor</Th><Th>Device</Th>{!compact && <Th>Time</Th>}<Th>Transaction</Th></tr></thead>
      <tbody>{events.map((event) => (
        <Tr key={event.id ?? `${event.event_type}-${securityEventTimestamp(event)}`}>
          <Td><span className="flex items-center gap-2"><ShieldAlert className="h-4 w-4 text-slate-500" />{event.event_type || "Unknown event"}</span></Td>
          <Td><Badge tone={event.status === "FAILED" ? "red" : event.status === "SUCCESS" ? "emerald" : "slate"}>{event.status || "UNKNOWN"}</Badge></Td>
          <Td>{event.actor_id || "—"}</Td><Td>{event.device_id || "—"}</Td>{!compact && <Td>{securityEventTimestamp(event) ? formatDateTime(securityEventTimestamp(event)) : "—"}</Td>}<Td><HashText value={event.blockchain_transaction_id} /></Td>
        </Tr>
      ))}</tbody>
    </Table>
  );
}
