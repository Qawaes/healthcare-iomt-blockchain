import { ShieldAlert } from "lucide-react";

export default function AccessDenied({ onLogout }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-abyss px-4 text-slate-200">
      <section className="w-full max-w-lg rounded-2xl border border-edge/60 bg-panel p-8 text-center">
        <ShieldAlert className="mx-auto h-10 w-10 text-amber-300" aria-hidden="true" />
        <h1 className="mt-4 text-xl font-semibold text-slate-50">Access denied</h1>
        <p className="mt-2 text-sm text-slate-400">
          Your account is not authorized to view this dashboard data. No protected records are displayed.
        </p>
        <button
          type="button"
          onClick={onLogout}
          className="mt-6 rounded-lg border border-edge px-4 py-2 text-sm font-medium text-slate-200 hover:border-cyan-500/40 hover:text-cyan-200"
        >
          Sign out
        </button>
      </section>
    </main>
  );
}
