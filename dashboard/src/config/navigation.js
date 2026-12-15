import {
  LayoutDashboard,
  Users,
  Stethoscope,
  Cpu,
  Activity,
  ShieldAlert,
  Link as LinkIcon,
  Radar,
  FileText,
  Settings,
} from "lucide-react";

/** Primary navigation — rendered by the Sidebar and resolved by the Topbar. */
export const NAV_ITEMS = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard, path: "/" },
  { id: "patients", label: "Patients", icon: Users, path: "/patients" },
  { id: "workers", label: "Healthcare Workers", icon: Stethoscope, path: "/healthcare-workers" },
  { id: "devices", label: "IoMT Devices", icon: Cpu, path: "/devices" },
  { id: "sensors", label: "Sensor Monitoring", icon: Activity, path: "/sensors" },
  { id: "security", label: "Security Events", icon: ShieldAlert, path: "/security-events" },
  { id: "blockchain", label: "Blockchain Audit", icon: LinkIcon, path: "/blockchain" },
  { id: "ids", label: "IDS / Threat Detection", icon: Radar, path: "/ids" },
  { id: "logs", label: "System Logs", icon: FileText, path: "/system-logs" },
  { id: "settings", label: "Settings", icon: Settings, path: "/settings" },
];

/** Page title + subtitle shown in the Topbar for each route. */
export const PAGE_META = {
  "/": {
    title: "Security Operations Dashboard",
    subtitle: "Healthcare IoMT Monitoring & Blockchain Security",
  },
  "/patients": {
    title: "Patient Registry",
    subtitle: "Anonymized patient monitoring overview",
  },
  "/healthcare-workers": {
    title: "Healthcare Workers",
    subtitle: "RFID identities, roles & authorization",
  },
  "/devices": {
    title: "IoMT Devices",
    subtitle: "Device fleet, authorization & security posture",
  },
  "/sensors": {
    title: "Sensor Monitoring",
    subtitle: "Live & historical DS18B20 telemetry",
  },
  "/security-events": {
    title: "Security Events",
    subtitle: "Event investigation & audit trail",
  },
  "/blockchain": {
    title: "Blockchain Audit",
    subtitle: "Immutable transaction ledger explorer",
  },
  "/ids": {
    title: "IDS / Threat Detection",
    subtitle: "Intrusion detection & security posture",
  },
  "/system-logs": {
    title: "System Logs",
    subtitle: "Platform & audit log stream",
  },
  "/settings": {
    title: "Settings",
    subtitle: "Platform configuration & connectivity",
  },
};

export const DEFAULT_PAGE_META = {
  title: "HealthSecure IoMT",
  subtitle: "Healthcare IoMT Security Operations",
};
