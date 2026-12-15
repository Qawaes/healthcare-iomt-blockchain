import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Info,
  RefreshCw,
  Search,
  ShieldAlert,
} from "lucide-react";

import {
  Badge,
  ErrorState,
  LoadingState,
  PageHeader,
  Panel,
  Select,
  Table,
  Td,
  Th,
  Tr,
} from "../components/ui";
import { useApiData } from "../hooks/useApiData";
import { useNow } from "../hooks/useNow";
import { getSystemLogs } from "../services/api";
import { formatDateTime } from "../utils/format";

const LEVEL_META = {
  INFO: { tone: "cyan", icon: Info },
  WARN: { tone: "amber", icon: AlertTriangle },
  SECURITY: { tone: "red", icon: ShieldAlert },
  BLOCKCHAIN: { tone: "indigo", icon: CheckCircle2 },
};

const RANGE_HOURS = { "1h": 1, "24h": 24, "7d": 168, all: Infinity };
const EMPTY_LOGS = [];

function LevelBadge({ level }) {
  const meta = LEVEL_META[level] ?? { tone: "slate", icon: FileText };
  return (
    <Badge tone={meta.tone} icon={meta.icon}>
      {level}
    </Badge>
  );
}

function SummaryCard({ label, value, tone = "slate" }) {
  const colors = {
    cyan: "text-cyan-300",
    amber: "text-amber-300",
    red: "text-red-300",
    slate: "text-slate-100",
  };

  return (
    <div className="rounded-lg border border-edge/50 bg-raised/30 px-4 py-3">
      <p className="text-[11px] uppercase tracking-wider text-slate-500">{label}</p>
      <p className={`mt-1 text-2xl font-semibold ${colors[tone]}`}>{value}</p>
    </div>
  );
}

export default function SystemLogs() {
  const { data, loading, error, refetch } = useApiData(getSystemLogs);
  const now = useNow(10_000);
  const [query, setQuery] = useState("");
  const [level, setLevel] = useState("ALL");
  const [source, setSource] = useState("ALL");
  const [range, setRange] = useState("24h");

  const logs = data ?? EMPTY_LOGS;
  const sourceOptions = useMemo(
    () => [
      { value: "ALL", label: "All sources" },
      ...[...new Set(logs.map((log) => log.source).filter(Boolean))].sort().map((value) => ({
        value,
        label: value,
      })),
    ],
    [logs],
  );

  const filteredLogs = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    const cutoff = range === "all" ? 0 : now - RANGE_HOURS[range] * 3_600_000;

    return logs.filter((log) => {
      const timestamp = new Date(log.timestamp).getTime();
      const matchesLevel = level === "ALL" || log.level === level;
      const matchesSource = source === "ALL" || log.source === source;
      const matchesRange = range === "all" || timestamp >= cutoff;
      const matchesQuery =
        !normalizedQuery ||
        [log.message, log.source, log.level].some((value) =>
          String(value ?? "").toLowerCase().includes(normalizedQuery),
        );

      return matchesLevel && matchesSource && matchesRange && matchesQuery;
    });
  }, [logs, query, level, source, range, now]);

  const counts = useMemo(
    () => ({
      total: filteredLogs.length,
      info: filteredLogs.filter((log) => log.level === "INFO").length,
      warnings: filteredLogs.filter((log) => log.level === "WARN").length,
      security: filteredLogs.filter((log) => log.level === "SECURITY").length,
    }),
    [filteredLogs],
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="System Logs"
        description="Security-event records and blockchain transaction records returned by the API; this is not a general operating-system or gateway log."
        actions={
          <button
            type="button"
            onClick={refetch}
            className="inline-flex items-center gap-2 rounded-lg border border-edge bg-raised px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-cyan-500/30 hover:text-cyan-300"
            title="Refresh system logs"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <SummaryCard label="Visible entries" value={counts.total} />
        <SummaryCard label="Informational" value={counts.info} tone="cyan" />
        <SummaryCard label="Warnings" value={counts.warnings} tone="amber" />
        <SummaryCard label="Security events" value={counts.security} tone="red" />
      </section>

      <Panel className="p-4 sm:p-5">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-center">
          <label className="relative block xl:max-w-sm xl:flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search messages or sources..."
              aria-label="Search system logs"
              className="w-full rounded-lg border border-edge bg-raised py-2 pl-9 pr-3 text-xs text-slate-200 outline-none placeholder:text-slate-600 focus:border-cyan-500/50"
            />
          </label>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:flex">
            <Select
              value={level}
              onChange={setLevel}
              ariaLabel="Filter by log level"
              options={[
                { value: "ALL", label: "All levels" },
                { value: "INFO", label: "Info" },
                { value: "WARN", label: "Warnings" },
                { value: "SECURITY", label: "Security" },
                { value: "BLOCKCHAIN", label: "Blockchain" },
              ]}
            />
            <Select value={source} onChange={setSource} ariaLabel="Filter by log source" options={sourceOptions} />
            <Select
              value={range}
              onChange={setRange}
              ariaLabel="Filter by time range"
              options={[
                { value: "1h", label: "Last hour" },
                { value: "24h", label: "Last 24 hours" },
                { value: "7d", label: "Last 7 days" },
                { value: "all", label: "All time" },
              ]}
            />
          </div>
        </div>

        <div className="mt-4">
          {loading && !data ? (
            <LoadingState message="Loading system logs..." />
          ) : error ? (
            <ErrorState title="Unable to load system records" message="Security-event and blockchain records could not be loaded." onRetry={refetch} />
          ) : !filteredLogs.length ? (
            <div className="py-12 text-center">
              <FileText className="mx-auto h-8 w-8 text-slate-600" />
              <p className="mt-2 text-sm text-slate-400">No log entries match the current filters.</p>
            </div>
          ) : (
            <Table minWidth="min-w-[900px]">
              <thead>
                <tr>
                  <Th>Timestamp</Th>
                  <Th>Level</Th>
                  <Th>Source</Th>
                  <Th>Message</Th>
                </tr>
              </thead>
              <tbody>
                {filteredLogs.map((log) => (
                  <Tr key={log.id ?? `${log.timestamp}-${log.message}`}>
                    <Td className="whitespace-nowrap text-xs text-slate-500">{formatDateTime(log.timestamp)}</Td>
                    <Td><LevelBadge level={log.level} /></Td>
                    <Td className="hash text-xs font-medium text-slate-300">{log.source ?? "SYSTEM"}</Td>
                    <Td className="max-w-3xl text-sm leading-relaxed text-slate-300">{log.message}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      </Panel>
    </div>
  );
}
