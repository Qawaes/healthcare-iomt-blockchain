import { ArrowLeftRight } from "lucide-react";
import { STATUS_TONES } from "../config/tokens";
import { cn } from "../utils/format";
import { Badge, EmptyState, HashText, Panel, SectionHeader, StatusBadge, Table, Td, Th, Tr } from "./ui";

const TYPE_TONES = {
  RFID_AUTHENTICATION: "cyan",
  SENSOR_READING: "emerald",
  DEVICE_REGISTRATION: "indigo",
  WORKER_REGISTRATION: "blue",
};

/** Latest blockchain transactions with copyable identifiers. */
export function LatestTransactions({ transactions, className, title = "Latest Blockchain Transactions", subtitle = "Newest sealed transactions" }) {
  return (
    <Panel className={cn("flex flex-col p-5", className)}>
      <SectionHeader icon={ArrowLeftRight} title={title} subtitle={subtitle} />

      {!transactions?.length ? (
        <EmptyState icon={ArrowLeftRight} title="No transactions yet" hint="Validated transactions appear here." />
      ) : (
        <div className="mt-2">
          <Table minWidth="min-w-[820px]">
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
                <Tr key={tx.transaction_id}>
                  <Td>
                    <HashText value={tx.transaction_id} head={8} tail={4} label="transaction id" />
                  </Td>
                  <Td>
                    <Badge tone={TYPE_TONES[tx.transaction_type] ?? "slate"}>{tx.transaction_type}</Badge>
                  </Td>
                  <Td>
                    <span className="hash text-xs text-slate-300">{tx.device_id}</span>
                  </Td>
                  <Td>
                    <span className="hash text-xs text-slate-300">{tx.actor_id}</span>
                  </Td>
                  <Td>
                    <span className="hash text-xs text-cyan-300">#{tx.block_index}</span>
                  </Td>
                  <Td>
                    <HashText value={tx.transaction_hash} head={8} tail={4} label="transaction hash" />
                  </Td>
                  <Td>
                    <StatusBadge status={tx.status} />
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
      <p className={cn("mt-3 text-[11px] text-slate-500", !transactions?.length && "hidden")}>
        Payloads are AES-256-GCM encrypted — only metadata is visible in the explorer.
      </p>
    </Panel>
  );
}
