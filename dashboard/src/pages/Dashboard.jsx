import { Activity, Cpu, ShieldAlert, Users, Blocks } from "lucide-react";
import { useApiData } from "../hooks/useApiData";
import { getDashboardSummary, getPatients, getDevices, getSecurityEvents, getBlockchainTransactions } from "../services/api";
import { StatCard } from "../components/StatCard";
import { PatientSummary } from "../components/PatientSummary";
import { DeviceTable } from "../components/DeviceTable";
import { LatestTransactions } from "../components/LatestTransactions";
import { SecurityEventsTable } from "../components/SecurityEventsTable";
import { ErrorState, LoadingState, Panel } from "../components/ui";
import { selectAlertPatients } from "../utils/apiData";
import { LiveVitals } from "../components/LiveVitals";

export default function Dashboard() {
  const summary = useApiData(getDashboardSummary);
  const patients = useApiData(getPatients);
  const devices = useApiData(getDevices);
  const events = useApiData(getSecurityEvents);
  const transactions = useApiData(() => getBlockchainTransactions(8));

  if (summary.loading) return <Panel className="p-5"><LoadingState message="Loading dashboard…" /></Panel>;
  if (summary.error) return <Panel className="p-5"><ErrorState title="Dashboard unavailable" message="The dashboard summary could not be loaded." onRetry={summary.refetch} /></Panel>;

  const kpis = summary.data?.kpis || {};
  const alertPatients = selectAlertPatients(patients.data);
  return (
    <div className="space-y-5">
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard icon={Users} label="Patients" value={kpis.patients?.value} subtext={kpis.patients?.subtext} tone="cyan" />
        <StatCard icon={Cpu} label="Devices" value={kpis.devices?.value} subtext={kpis.devices?.subtext} tone="emerald" />
        <StatCard icon={ShieldAlert} label="Security Events" value={kpis.securityEvents?.value} subtext={kpis.securityEvents?.subtext} tone="amber" />
        <StatCard icon={Blocks} label="Transactions" value={kpis.blockchain?.value} subtext={kpis.blockchain?.subtext} tone="indigo" />
        <StatCard icon={Activity} label="Threat Events" value={kpis.threats?.value} subtext={kpis.threats?.subtext} tone="red" />
      </section>
      <LiveVitals />
      <PatientSummary
        summary={summary.data?.patientSummary}
        alertPatients={alertPatients}
        alertPatientsLoading={patients.loading}
        alertPatientsError={patients.error}
        onRetryAlertPatients={patients.refetch}
      />
      <div className="grid gap-5 xl:grid-cols-2">
        <Panel className="p-5">
          {devices.loading ? <LoadingState message="Loading registered devices…" />
            : devices.error ? <ErrorState title="Devices unavailable" message="Registered devices could not be loaded." onRetry={devices.refetch} />
              : <DeviceTable devices={devices.data || []} />}
        </Panel>
        <Panel className="p-5">
          {transactions.loading ? <LoadingState message="Loading transactions…" />
            : transactions.error ? <ErrorState title="Transactions unavailable" message="Blockchain transaction metadata could not be loaded." onRetry={transactions.refetch} />
              : <LatestTransactions transactions={transactions.data || []} />}
        </Panel>
      </div>
      <Panel className="p-5">
        {events.loading ? <LoadingState message="Loading security events…" />
          : events.error ? <ErrorState title="Security events unavailable" message="Security events could not be loaded." onRetry={events.refetch} />
            : <SecurityEventsTable events={(events.data || []).slice(0, 10)} />}
      </Panel>
    </div>
  );
}
