import { ChevronLeft, ChevronRight, LogOut, ShieldCheck } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { NAV_ITEMS } from "../config/navigation";
import { cn } from "../utils/format";

const NAV_GROUPS = [
  { label: "Overview", ids: ["dashboard"] },
  { label: "Registry", ids: ["patients", "workers", "devices"] },
  { label: "Monitoring", ids: ["sensors", "security", "IDS"] },
  { label: "Audit", ids: ["blockchain", "logs"] },
  { label: "System", ids: ["settings"] },
];

function isActive(path, pathname) {
  if (path === "/") return pathname === "/";
  return pathname === path || pathname.startsWith(`${path}/`);
}

/**
 * Application sidebar.
 * Desktop (lg+): persistent, collapsible to an icon rail.
 * Below lg: off-canvas drawer controlled by `mobileOpen`.
 */
export function Sidebar({ collapsed, onToggleCollapse, mobileOpen, onNavigate, onLogout }) {
  const { pathname } = useLocation();

  return (
    <aside
      aria-label="Primary navigation"
      className={cn(
        "fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-edge/60 bg-deep/95 backdrop-blur-xl transition-all duration-300 ease-out",
        "lg:z-30 lg:translate-x-0",
        collapsed ? "lg:w-[76px]" : "lg:w-64",
        mobileOpen ? "translate-x-0 shadow-2xl" : "-translate-x-full",
      )}
    >
      {/* Brand */}
      <div className={cn("flex h-16 shrink-0 items-center gap-3 border-b border-edge/60 px-4", collapsed && "lg:justify-center lg:px-0")}>
        <span className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-cyan-400/30 bg-gradient-to-br from-cyan-500/25 to-indigo-500/15 text-cyan-300 shadow-[0_0_18px_rgb(6_182_212/0.25)]">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
        </span>
        {!collapsed && (
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold tracking-tight text-slate-100">
              HealthSecure <span className="text-cyan-400">IoMT</span>
            </p>
            <p className="truncate text-[10px] uppercase tracking-[0.18em] text-slate-500">
              Security Operations
            </p>
          </div>
        )}
        {/* Collapse toggle — desktop only */}
        <button
          type="button"
          onClick={onToggleCollapse}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className={cn(
            "ml-auto hidden h-7 w-7 items-center justify-center rounded-lg border border-edge/70 bg-panel text-slate-400 transition-colors hover:text-cyan-300 lg:flex",
            collapsed && "lg:absolute lg:right-[-14px] lg:top-4 lg:z-10 lg:shadow-lg",
          )}
        >
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto overflow-x-hidden px-3 py-4">
        {NAV_GROUPS.map((group) => (
          <div key={group.label} className="mb-5 last:mb-0">
            {!collapsed && (
              <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-600">
                {group.label}
              </p>
            )}
            {collapsed && <div className="mx-auto mb-3 h-px w-8 bg-edge/50 lg:block" />}
            <ul className="space-y-1">
              {group.ids
                .map((id) => NAV_ITEMS.find((item) => item.id === id))
                .filter(Boolean)
                .map((item) => {
                  const active = isActive(item.path, pathname);
                  const Icon = item.icon;
                  return (
                    <li key={item.id}>
                      <Link
                        to={item.path}
                        onClick={onNavigate}
                        aria-current={active ? "page" : undefined}
                        title={collapsed ? item.label : undefined}
                        className={cn(
                          "group relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-all",
                          collapsed && "lg:justify-center lg:px-0",
                          active
                            ? "bg-cyan-500/10 text-cyan-300"
                            : "text-slate-400 hover:bg-raised/70 hover:text-slate-100",
                        )}
                      >
                        {active && (
                          <span
                            aria-hidden="true"
                            className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full bg-cyan-400 shadow-[0_0_8px_rgb(34_211_238/0.8)]"
                          />
                        )}
                        <Icon
                          className={cn("h-4.5 w-4.5 shrink-0 transition-colors", active && "drop-shadow-[0_0_6px_rgb(34_211_238/0.5)]")}
                          aria-hidden="true"
                        />
                        <span className={cn("truncate", collapsed && "lg:hidden")}>{item.label}</span>
                      </Link>
                    </li>
                  );
                })}
            </ul>
          </div>
        ))}
      </nav>

      {/* Footer — user */}
      <div className="shrink-0 border-t border-edge/60 px-3 py-4">
        <div className={cn("flex items-center gap-3 px-1", collapsed && "lg:flex-col lg:px-0")}>
          <span
            aria-hidden="true"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-indigo-400/30 bg-gradient-to-br from-indigo-500/25 to-cyan-500/15 text-xs font-semibold text-indigo-200"
          >
            SO
          </span>
          {!collapsed && (
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-slate-200">Authenticated worker</p>
              <p className="text-[10px] capitalize text-slate-500">Access: authorized by API</p>
            </div>
          )}
          <button
            type="button"
            onClick={onLogout}
            aria-label="Log out"
            title="Log out"
            className="rounded-lg p-2 text-slate-500 transition-colors hover:bg-red-500/10 hover:text-red-300"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>
    </aside>
  );
}
