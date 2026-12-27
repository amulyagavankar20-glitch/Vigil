import { useState, type FormEvent } from "react";
import { changePassword } from "../lib/api";
import { useAuth } from "../hooks/useAuth";
import { btnPrimary, ErrorNote, inputCls } from "../components/ui";
import DatabaseTab from "../components/admin/DatabaseTab";

export default function Account() {
  const user = useAuth((s) => s.user);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (next.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (next !== confirm) {
      setError("New passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await changePassword(current, next);
      setCurrent("");
      setNext("");
      setConfirm("");
      setNotice("Password changed. Existing sessions stay signed in until their tokens expire.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change password");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-3xl space-y-4 py-6">
      <div>
        <h1 className="text-lg font-semibold">Account</h1>
        <p className="text-sm text-slate-500">
          {user?.email} · {user?.role}
        </p>
      </div>

      <form onSubmit={onSubmit} className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div>
          <h2 className="text-sm font-semibold">Change password</h2>
          <p className="text-xs text-slate-500">Use at least 8 characters.</p>
        </div>
        <label className="block space-y-1 text-sm">
          <span>Current password</span>
          <input className={`${inputCls} w-full`} type="password" autoComplete="current-password"
            value={current} onChange={(e) => setCurrent(e.target.value)} required />
        </label>
        <label className="block space-y-1 text-sm">
          <span>New password</span>
          <input className={`${inputCls} w-full`} type="password" autoComplete="new-password"
            value={next} onChange={(e) => setNext(e.target.value)} required minLength={8} />
        </label>
        <label className="block space-y-1 text-sm">
          <span>Confirm new password</span>
          <input className={`${inputCls} w-full`} type="password" autoComplete="new-password"
            value={confirm} onChange={(e) => setConfirm(e.target.value)} required minLength={8} />
        </label>
        {error && <ErrorNote error={error} />}
        {notice && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">{notice}</p>}
        <button disabled={busy} className={btnPrimary}>
          {busy ? "Changing…" : "Change password"}
        </button>
      </form>
      <section className="space-y-3">
        <div>
          <h2 className="text-sm font-semibold">Your database</h2>
          <p className="text-xs text-slate-500">Connect your account to a Postgres database.</p>
        </div>
        <DatabaseTab />
      </section>
    </main>
  );
}
