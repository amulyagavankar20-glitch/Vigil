import { useEffect, useMemo, useState } from "react";
import { adminCatalog, adminRoles, adminSetPermissions, type AdminRole } from "../../lib/api";
import { useAsync } from "../../hooks/useAsync";
import { btnPrimary, ErrorNote, Spinner } from "../ui";

const keyOf = (s: string, t: string) => `${s}.${t}`;

export default function AccessTab() {
  const catalog = useAsync(adminCatalog, []);
  const roles = useAsync(adminRoles, []);
  const [draft, setDraft] = useState<Record<number, Set<string>>>({});
  const [saving, setSaving] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (roles.data) {
      setDraft(Object.fromEntries(roles.data.map((r) => [r.id, new Set(r.permissions.map((p) => keyOf(p.schema_name, p.table_name)))])));
    }
  }, [roles.data]);

  const rows = useMemo(() => {
    const out: { key: string; schema: string; table: string; label: string; wildcard: boolean; comment: string }[] = [];
    const schemas = [...new Set((catalog.data ?? []).map((t) => t.schema_name))].sort();
    for (const s of schemas) {
      out.push({ key: keyOf(s, "*"), schema: s, table: "*", label: `${s}.* (every table, including future ones)`, wildcard: true, comment: "" });
      for (const t of (catalog.data ?? []).filter((x) => x.schema_name === s)) {
        out.push({ key: keyOf(s, t.name), schema: s, table: t.name, label: t.name, wildcard: false, comment: t.comment });
      }
    }
    return out;
  }, [catalog.data]);

  const dirty = (r: AdminRole) => {
    const a = [...(draft[r.id] ?? [])].sort().join("|");
    const b = r.permissions.map((p) => keyOf(p.schema_name, p.table_name)).sort().join("|");
    return a !== b;
  };

  function toggle(roleId: number, key: string) {
    setSaved(null);
    setDraft((d) => {
      const next = new Set(d[roleId]);
      next.has(key) ? next.delete(key) : next.add(key);
      return { ...d, [roleId]: next };
    });
  }

  async function save(r: AdminRole) {
    setSaving(r.id);
    setError(null);
    setSaved(null);
    try {
      const grants = [...draft[r.id]].map((k) => {
        const i = k.indexOf(".");
        return { schema_name: k.slice(0, i), table_name: k.slice(i + 1) };
      });
      const updated = await adminSetPermissions(r.id, grants);
      roles.setData((list) => (list ?? []).map((x) => (x.id === updated.id ? updated : x)));
      setSaved(`Saved access for ${r.name}. It applies on its users' next request.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save");
    } finally {
      setSaving(null);
    }
  }

  if (catalog.error || roles.error) {
    return <ErrorNote error={(catalog.error || roles.error)!} onRetry={() => { catalog.reload(); roles.reload(); }} />;
  }
  if (!catalog.data || !roles.data) return <Spinner />;

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Choose which tables each role can query. The assistant never sees tables a role can't access, and every query is checked against these grants again before it runs.
      </p>
      {error && <ErrorNote error={error} />}
      {saved && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">{saved}</p>}
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-100 text-xs dark:bg-slate-800">
            <tr>
              <th className="px-3 py-2 uppercase text-slate-500">Table</th>
              {roles.data.map((r) => (
                <th key={r.id} className="px-3 py-2 text-center">
                  <div className="font-semibold">{r.name}</div>
                  <div className="font-normal text-slate-500">{r.user_count} user{r.user_count === 1 ? "" : "s"}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} className={`border-t border-slate-100 dark:border-slate-800 ${row.wildcard ? "bg-slate-50 font-medium dark:bg-slate-900/60" : ""}`}>
                <td className={`px-3 py-2 ${row.wildcard ? "" : "pl-8"}`}>
                  {row.label}
                  {row.comment && <div className="text-xs font-normal text-slate-500">{row.comment}</div>}
                </td>
                {roles.data!.map((r) => {
                  const set = draft[r.id];
                  const viaWildcard = !row.wildcard && set?.has(keyOf(row.schema, "*"));
                  return (
                    <td key={r.id} className="px-3 py-2 text-center">
                      <input type="checkbox" className="h-4 w-4" aria-label={`${r.name} can query ${row.key}`}
                        checked={!!set?.has(row.key) || !!viaWildcard} disabled={!!viaWildcard}
                        title={viaWildcard ? `Granted through ${row.schema}.*` : undefined}
                        onChange={() => toggle(r.id, row.key)} />
                    </td>
                  );
                })}
              </tr>
            ))}
            <tr className="border-t border-slate-200 dark:border-slate-700">
              <td className="px-3 py-2" />
              {roles.data.map((r) => (
                <td key={r.id} className="px-3 py-2 text-center">
                  <button className={btnPrimary} disabled={!dirty(r) || saving === r.id} onClick={() => void save(r)}>
                    {saving === r.id ? "Saving…" : "Save"}
                  </button>
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}
