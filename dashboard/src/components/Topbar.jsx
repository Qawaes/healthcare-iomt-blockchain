import { useLocation } from "react-router-dom";
import { Menu, Bell } from "lucide-react";
import { PAGE_META, DEFAULT_PAGE_META } from "../config/navigation";
import { useApiData } from "../hooks/useApiData";
import { getNotifications } from "../services/api";
import { useNow } from "../hooks/useNow";
import { requestState, visibleNotifications } from "../utils/apiData";

export function Topbar({ onOpenSidebar }) {
  const location = useLocation();
  const meta = PAGE_META[location.pathname] || DEFAULT_PAGE_META;
  const notifications = useApiData(getNotifications);
  const now = useNow(30_000);
  const activeNotifications = visibleNotifications(notifications.data)
    .filter((item) => item.severity !== "success");
  const count = activeNotifications.length;
  const notificationsState = requestState(notifications);
  const notificationStatus = notificationsState === "loading"
    ? "Loading notifications"
    : notificationsState === "error" || notificationsState === "unavailable"
      ? "Notifications unavailable"
      : count
        ? `${count} active notifications`
        : "No active notifications";

  return (
    <header className="sticky top-0 z-20 flex h-[72px] items-center justify-between border-b border-edge/60 bg-deep/95 px-4 backdrop-blur sm:px-6">
      <div className="flex items-center gap-3">
        <button type="button" aria-label="Open navigation" onClick={onOpenSidebar} className="rounded-lg border border-edge p-2 text-slate-300 lg:hidden"><Menu className="h-4 w-4" /></button>
        <div><h1 className="text-sm font-semibold text-slate-100 sm:text-base">{meta.title}</h1><p className="hidden text-xs text-slate-500 sm:block">{meta.subtitle}</p></div>
      </div>
      <div className="flex items-center gap-3">
        <span className="hidden text-xs text-slate-500 md:block">{now.toLocaleTimeString()}</span>
        <div className="flex items-center gap-2">
          <span
            role={notifications.error ? "status" : undefined}
            className={`hidden text-[11px] md:inline ${notifications.error ? "text-amber-300" : "text-slate-500"}`}
          >
            {notificationStatus}
          </span>
          <button
            type="button"
            onClick={notifications.refetch}
            aria-label={notificationStatus}
            title={notificationStatus}
            className="relative rounded-lg border border-edge p-2 text-slate-400"
          >
            <Bell className="h-4 w-4" />
            {count > 0 && <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[9px] text-white">{count}</span>}
          </button>
        </div>
      </div>
    </header>
  );
}
