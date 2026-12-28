import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { btnPrimary, inputCls } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

export default function Login() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to="/" replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4 py-10">
      <div className="grid w-full max-w-5xl overflow-hidden rounded-[2rem] border border-white/80 bg-white/70 shadow-[0_30px_90px_rgba(26,56,62,.12)] backdrop-blur-xl dark:border-slate-800 dark:bg-slate-900/70 lg:grid-cols-[1fr_.9fr]">
        <aside className="relative hidden min-h-[560px] overflow-hidden bg-[#343b28] p-10 text-white lg:flex lg:flex-col lg:justify-between">
          <div className="absolute -right-20 -top-14 h-72 w-72 rounded-full bg-moss-500/45 blur-2xl" />
          <div className="absolute -bottom-24 -left-20 h-80 w-80 rounded-full bg-plum-500/35 blur-3xl" />
          <div className="relative flex items-center gap-3 text-lg font-bold">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-white/15">V</span> Vigil
          </div>
          <div className="relative max-w-md">
            <p className="mb-4 text-xs font-bold tracking-[.2em] text-[#e6c77b]">ASK · REVIEW · UNDERSTAND</p>
            <h1 className="text-4xl font-semibold leading-tight tracking-tight">Your data has a story. Start with a question.</h1>
            <p className="mt-5 text-sm leading-6 text-white/70">Explore your database in plain English, with access controls and human review before SQL runs.</p>
          </div>
          <div className="relative flex items-center gap-2 text-xs text-white/60"><span className="h-2 w-2 rounded-full bg-[#df7859]" /> Read-only by design</div>
        </aside>
        <form onSubmit={onSubmit} className="mx-auto flex w-full max-w-md flex-col justify-center space-y-5 p-7 sm:p-10 lg:max-w-none">
          <div>
            <span className="mb-4 grid h-10 w-10 place-items-center rounded-2xl bg-moss-100 text-lg text-moss-700 dark:bg-moss-900/60 dark:text-moss-100 lg:hidden">V</span>
            <h2 className="text-2xl font-semibold tracking-tight">Welcome back</h2>
            <p className="mt-1 text-sm text-slate-500">Sign in to continue to your data workspace.</p>
          </div>
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Email</span>
            <input className={`${inputCls} w-full`} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Password</span>
            <input className={`${inputCls} w-full`} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </label>
          {error && <p role="alert" className="rounded-xl border border-clay-100 bg-clay-100/70 px-3 py-2 text-sm text-clay-700">{error}</p>}
          <button disabled={busy} className={`${btnPrimary} w-full justify-center py-2.5`}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          <p className="text-center text-xs text-slate-400">Your connection is protected by Vigil access controls.</p>
        </form>
      </div>
    </div>
  );
}
