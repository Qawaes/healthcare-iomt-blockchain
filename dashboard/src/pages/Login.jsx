import { useState } from "react";
import { Navigate } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import { clearSession, isSessionActive } from "../auth/session.js";
import { useAuthSession } from "../auth/useAuthSession.js";
import { beginAuthentication, completeAuthentication } from "../services/auth.js";
import { ApiError } from "../services/api.js";

function loginErrorMessage(error, step) {
  if (!(error instanceof ApiError)) {
    return error.message || "Unable to complete sign-in. Please try again.";
  }
  if (error.status === 401) {
    return step === "totp"
      ? "The code is invalid or the challenge expired. Sign in again."
      : "Username or password is incorrect.";
  }
  if (error.status === 403) {
    return "This account cannot sign in. Contact an administrator.";
  }
  if (error.status === 429) {
    return "Too many attempts. Please wait before trying again.";
  }
  if (error.status === 503) {
    return "Authentication is temporarily unavailable. Please try again later.";
  }
  if (error.status === null) {
    return "Unable to reach the sign-in service. Check your connection and try again.";
  }
  return "Sign-in could not be completed. Please try again.";
}

export default function Login() {
  const session = useAuthSession();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const challengeActive = Boolean(
    session.challengeToken && session.challengeExpiresAt > Date.now(),
  );

  if (isSessionActive(session)) return <Navigate to="/" replace />;

  async function submitPassword(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await beginAuthentication(username, password);
      setPassword("");
    } catch (caught) {
      setError(loginErrorMessage(caught, "password"));
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await completeAuthentication(code);
      setCode("");
    } catch (caught) {
      setError(
        caught instanceof ApiError && caught.status === 401
          ? "The code could not be verified. Check it is current, or start over if the challenge expired."
          : loginErrorMessage(caught, "totp"),
      );
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-abyss px-4 py-10 text-slate-200">
      <section className="w-full max-w-md rounded-2xl border border-edge/60 bg-panel p-6 shadow-2xl sm:p-8">
        <div className="mb-7 flex items-center gap-3">
          <span className="flex h-11 w-11 items-center justify-center rounded-xl border border-cyan-400/30 bg-cyan-500/10 text-cyan-300">
            <ShieldCheck className="h-6 w-6" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-lg font-semibold text-slate-50">HealthSecure IoMT</h1>
            <p className="text-xs text-slate-400">Sign in to continue</p>
          </div>
        </div>

        {session.challengeExpired && !challengeActive && (
          <p role="status" className="mb-4 rounded-lg border border-amber-500/20 bg-amber-500/5 p-3 text-sm text-amber-200">
            Your verification challenge expired. Sign in again.
          </p>
        )}
        {error && (
          <p role="alert" className="mb-4 rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200">
            {error}
          </p>
        )}

        {challengeActive ? (
          <form onSubmit={submitCode} className="space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">Two-factor verification</h2>
              <p className="mt-1 text-xs text-slate-400">
                Enter the current six-digit code from your authenticator app.
              </p>
            </div>
            <label className="block text-xs font-medium text-slate-300">
              Authentication code
              <input
                autoComplete="one-time-code"
                inputMode="numeric"
                pattern="[0-9]{6}"
                maxLength={6}
                required
                value={code}
                onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                className="mt-1.5 w-full rounded-lg border border-edge bg-raised px-3 py-2.5 text-sm tracking-[0.3em] text-slate-100 outline-none focus:border-cyan-500/50"
              />
            </label>
            <button
              type="submit"
              disabled={busy || code.length !== 6}
              className="w-full rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? "Verifying…" : "Verify and sign in"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setError("");
                setCode("");
                clearSession();
              }}
              className="w-full py-2 text-xs text-slate-400 hover:text-slate-200"
            >
              Start over
            </button>
          </form>
        ) : (
          <form onSubmit={submitPassword} className="space-y-4">
            <label className="block text-xs font-medium text-slate-300">
              Username
              <input
                autoComplete="username"
                required
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                className="mt-1.5 w-full rounded-lg border border-edge bg-raised px-3 py-2.5 text-sm text-slate-100 outline-none focus:border-cyan-500/50"
              />
            </label>
            <label className="block text-xs font-medium text-slate-300">
              Password
              <input
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="mt-1.5 w-full rounded-lg border border-edge bg-raised px-3 py-2.5 text-sm text-slate-100 outline-none focus:border-cyan-500/50"
              />
            </label>
            <button
              type="submit"
              disabled={busy || !username || !password}
              className="w-full rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? "Signing in…" : "Continue"}
            </button>
          </form>
        )}
      </section>
    </main>
  );
}
