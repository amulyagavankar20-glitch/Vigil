import { useEffect, useState, type FormEvent } from "react";
import {
  userDatabase, userResetDatabase, userSaveDatabase, userTestDatabase,
  type DatabaseConfig, type DatabaseInput, type DatabaseProbe,
} from "../../lib/api";
import { useAsync } from "../../hooks/useAsync";
import { Badge, btnGhost, btnPrimary, ErrorNote, fmtTime, inputCls, Spinner } from "../ui";

function toForm(c: DatabaseConfig): DatabaseInput {
  return {
    host: c.host ?? "",
    port: c.port ?? 5432,
    database: c.database ?? "",
    username: c.username ?? "",
    password: "",
    schemas: c.schemas.join(", "),
    ssl_mode: c.ssl_mode,
  };
}

export default function DatabaseTab() {
  const cfg = useAsync(userDatabase, []);
  const [form, setForm] = useState<DatabaseInput | null>(null);
  const [probe, setProbe] = useState<DatabaseProbe | null>(null);
  const [busy, setBusy] = useState<"test" | "save" | "reset" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (cfg.data) setForm(toForm(cfg.data));
  }, [cfg.data]);

  function field<K extends keyof DatabaseInput>(key: K, value: DatabaseInput[K]) {
    setProbe(null);
    setNotice(null);
    setForm((f) => (f ? { ...f, [key]: value } : f));
  }

  async function runTest() {
    if (!form) return;
    setBusy("test");
    setError(null);
    setNotice(null);
    setProbe(null);
    try {
      setProbe(await userTestDatabase(form));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not test the connection");
    } finally {
      setBusy(null);
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy("save");
    setError(null);
    setNotice(null);
    try {
      cfg.setData(await userSaveDatabase(form));
      setProbe(null);
      setNotice("Saved. Every worker applies it on its next request.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the connection");
    } finally {
      setBusy(null);
    }
  }

  async function reset() {
    if (!window.confirm("Reset to the TARGET_DATABASE_URL environment default?")) return;
    setBusy("reset");
    setError(null);
    setNotice(null);
    setProbe(null);
    try {
      cfg.setData(await userResetDatabase());
      setNotice("Reset. Workers fall back to the environment URL on their next request.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reset");
    } finally {
      setBusy(null);
    }
  }

  if (cfg.error) return <ErrorNote error={cfg.error} onRetry={cfg.reload} />;
  if (!cfg.data || !form) return <Spinner />;
  const saved = cfg.data.source === "saved";

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Point your account at a Postgres database. It connects with the read-only role you provide and
        re-checks that the role cannot write before saving. Table grants still decide what each user
        can query.
      </p>

      <div className="rounded-lg border border-slate-200 bg-white p-4 text-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={saved ? "green" : "slate"}>{saved ? "Your saved configuration" : "Deployment default"}</Badge>
          <span className="font-medium">
            {cfg.data.username ?? "—"}@{cfg.data.host ?? "—"}:{cfg.data.port ?? "—"}/{cfg.data.database ?? "—"}
          </span>
        </div>
        <div className="mt-1 text-slate-500">
          Schemas: {cfg.data.schemas.join(", ") || "—"}
          {cfg.data.has_password && " · password stored"}
        </div>
        <div className="mt-1 text-xs text-slate-500">
          Revision {cfg.data.revision.slice(0, 12)}
          {cfg.data.updated_at && ` · updated ${fmtTime(cfg.data.updated_at)}`}
        </div>
      </div>

      {error && <ErrorNote error={error} />}
      {notice && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">{notice}</p>}

      <form onSubmit={save} className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 text-sm">
            <span>Host</span>
            <input className={`${inputCls} w-full`} value={form.host} required
              onChange={(e) => field("host", e.target.value)} placeholder="postgres" />
          </label>
          <label className="space-y-1 text-sm">
            <span>Port</span>
            <input className={`${inputCls} w-full`} type="number" min={1} max={65535} value={form.port} required
              onChange={(e) => field("port", Number(e.target.value))} />
          </label>
          <label className="space-y-1 text-sm">
            <span>Database</span>
            <input className={`${inputCls} w-full`} value={form.database} required
              onChange={(e) => field("database", e.target.value)} placeholder="vigil" />
          </label>
          <label className="space-y-1 text-sm">
            <span>Read-only username</span>
            <input className={`${inputCls} w-full`} value={form.username} required autoComplete="off"
              onChange={(e) => field("username", e.target.value)} placeholder="vigil_ro" />
          </label>
          <label className="space-y-1 text-sm">
            <span>Password</span>
            <input className={`${inputCls} w-full`} type="password" value={form.password} autoComplete="new-password"
              onChange={(e) => field("password", e.target.value)}
              placeholder={cfg.data.has_password ? "leave blank to keep the stored password" : "read-only role password"} />
          </label>
          <label className="space-y-1 text-sm">
            <span>Schemas (comma-separated)</span>
            <input className={`${inputCls} w-full`} value={form.schemas} required
              onChange={(e) => field("schemas", e.target.value)} placeholder="analytics" />
          </label>
          <label className="space-y-1 text-sm">
            <span>Database TLS</span>
            <select className={`${inputCls} w-full`} value={form.ssl_mode}
              onChange={(e) => field("ssl_mode", e.target.value as DatabaseInput["ssl_mode"])}>
              <option value="prefer">Prefer TLS (recommended)</option>
              <option value="require">Require TLS</option>
              <option value="disable">Disable TLS (local only)</option>
            </select>
          </label>
        </div>

        <div className="flex flex-wrap gap-2">
          <button type="button" className={btnGhost} disabled={busy !== null} onClick={() => void runTest()}>
            {busy === "test" ? "Testing…" : "Test connection"}
          </button>
          <button className={btnPrimary} disabled={busy !== null}>
            {busy === "save" ? "Saving…" : "Save & apply"}
          </button>
          {saved && (
            <button type="button" className={btnGhost} disabled={busy !== null} onClick={() => void reset()}>
              {busy === "reset" ? "Resetting…" : "Reset to environment"}
            </button>
          )}
        </div>
      </form>

      {probe && (
        <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-4 text-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={probe.ok ? (probe.read_only ? "green" : "red") : "red"}>
              {probe.ok ? (probe.read_only ? "Read-only role verified" : "Write-capable role") : "Connection failed"}
            </Badge>
            {probe.ok && (
              <span className="text-slate-500">
                {probe.current_user}@{probe.database} · Postgres {probe.server_version} · {probe.tables.length} table
                {probe.tables.length === 1 ? "" : "s"}
              </span>
            )}
          </div>
          {!probe.ok && <ErrorNote error={probe.error ?? "Unknown error"} />}
          {probe.ok && probe.tables.length === 0 && (
            <p className="text-amber-700 dark:text-amber-400">
              No tables found in those schemas. Check the schema names before saving.
            </p>
          )}
          {probe.ok && probe.tables.length > 0 && (
            <p className="text-xs text-slate-500">
              {probe.tables.slice(0, 8).join(", ")}
              {probe.tables.length > 8 && ` … +${probe.tables.length - 8} more`}
            </p>
          )}
          {probe.write_reasons.length > 0 && (
            <ul className="list-inside list-disc text-xs text-red-700 dark:text-red-400">
              {probe.write_reasons.map((r) => <li key={r}>{r}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
