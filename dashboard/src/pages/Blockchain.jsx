import { Blocks, RefreshCw } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getBlockchainStatus, getBlockchainTransactions } from "../services/api";
import { LatestTransactions } from "../components/LatestTransactions";
import { StatCard } from "../components/StatCard";
import { ErrorState, LoadingState, PageHeader, Panel } from "../components/ui";

export default function Blockchain() {
  const status = useApiData(getBlockchainStatus);
  const transactions = useApiData(() => getBlockchainTransactions(50));
  if (status.loading) return <Panel className="p-5"><LoadingState message="Loading blockchain status…" /></Panel>;
  if (status.error) return <Panel className="p-5"><ErrorState title="Blockchain unavailable" message={status.error.message} onRetry={status.refetch} /></Panel>;
  return (
    <div className="space-y-5">
      <PageHeader icon={Blocks} title="Blockchain audit" subtitle="Local chain status and persisted transaction metadata" />
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard icon={Blocks} label="Blocks" value={status.data.length} tone="indigo" />
        <StatCard icon={RefreshCw} label="Transactions" value={status.data.transactions} tone="cyan" />
        <StatCard label="Consensus" value={status.data.consensus} tone="emerald" />
        <StatCard label="Ledger vs database" value={status.data.database_consistent === true ? "Consistent" : status.data.database_consistent === false ? "MISMATCH" : "Unknown"} subtext="Every recorded transaction is on the chain" tone={status.data.database_consistent === false ? "red" : "emerald"} />
        <StatCard label="Chain verification" value={status.data.chain_valid === true ? "Valid" : status.data.chain_valid === false ? "FAILED" : "Unknown"} subtext={status.data.verified_at ? `Checked ${new Date(status.data.verified_at).toLocaleTimeString()}` : undefined} tone={status.data.chain_valid === false ? "red" : "emerald"} />
      </section>
      <LatestTransactions transactions={transactions.data || []} title="Blockchain transaction history" subtitle="Persisted database and in-memory chain metadata" />
    </div>
  );
}
