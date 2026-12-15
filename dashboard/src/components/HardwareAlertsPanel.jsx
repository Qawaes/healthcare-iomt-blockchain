import { ShieldAlert } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getHardwareAlerts, verifyHardwareAlertChain } from "../services/api";
import { Badge, EmptyState, ErrorState, LoadingState, Panel, Table, Td, Th, Tr } from "./ui";
import { formatDateTime } from "../utils/format";

export const ALERT_KIND_LABELS = {
  LOGIN_PASSWORD_FAILURE: { label: "Wrong password", tone: "red" },
  LOGIN_TOTP_FAILURE: { label: "Wrong authentication code", tone: "red" },
  LOGIN_RATE_LIMITED: { label: "Login lockout", tone: "red" },
  DEVICE_AUTH_FAILURE: { label: "Device credentials rejected", tone: "red" },
  LOGIN_SUCCESS: { label: "Successful login", tone: "emerald" },
};

/** Tamper-evident audit trail of security events that drive the ESP32 alarm. */
export function HardwareAlertsPanel() {
  const alerts = useApiData(getHardwareAlerts);
  const chain = useApiData(verifyHardwareAlertChain);

  return (
    <Panel className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-5 w-5 text-red-300" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-slate-100">Alarm and login audit trail</h2>
        </div>
        {chain.data && (
          <Badge tone={chain.data.valid ? "emerald" : "red"}>
            {chain.data.valid ? `Audit chain verified (${chain.data.checked})` : `Audit chain BROKEN at #${chain.data.first_invalid_id}`}
          </Badge>
        )}
      </div>
      <p className="mt-1 text-xs text-slate-500">Each event is hash-chained; editing or deleting a record is detected. No usernames, passwords or codes are stored.</p>
      {alerts.loading && <LoadingState message="Loading audit trail…" />}
      {alerts.error && <ErrorState title="Audit trail unavailable" message="The audit trail could not be loaded." onRetry={alerts.refetch} />}
      {alerts.data && (alerts.data.length === 0 ? <EmptyState title="No security events recorded" /> : (
        <Table>
          <thead><tr><Th>Time</Th><Th>Event</Th><Th>Alarm sent to ESP32</Th></tr></thead>
          <tbody>
            {alerts.data.map((row) => {
              const kind = ALERT_KIND_LABELS[row.kind] ?? { label: row.kind, tone: "slate" };
              return (
                <Tr key={row.id}>
                  <Td>{formatDateTime(row.created_at)}</Td>
                  <Td><Badge tone={kind.tone}>{kind.label}</Badge></Td>
                  <Td>{row.suppressed ? "Recorded only (cooldown)" : row.delivered_at ? `Delivered to ${row.delivered_to}` : "Queued / not collected"}</Td>
                </Tr>
              );
            })}
          </tbody>
        </Table>
      ))}
    </Panel>
  );
}
