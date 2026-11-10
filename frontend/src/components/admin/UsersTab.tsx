import { useState, type FormEvent } from "react";
import { adminCreateUser, adminPatchUser, adminRoles, adminUsers, type AdminUser } from "../../lib/api";
import { useAsync } from "../../hooks/useAsync";
import { useAuth } from "../../hooks/useAuth";
import { Badge, btnGhost, btnPrimary, ErrorNote, fmtTime, inputCls, Spinner } from "../ui";

export default function UsersTab() {
  const me = useAuth((s) => s.user);
  const users = useAsync(adminUsers, []);
  const roles = useAsync(adminRoles, []);
  const [actionError, setActionError] = useState<string | null>(null);
  const [form, setForm] = useState({ email: "", full_name: "", password: "", role: "viewer" });
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function patch(u: AdminUser, body: Parameters<typeof adminPatchUser>[1], msg?: string) {
    setActionError(null);
    setNotice(null);
    try {
      const updated = await adminPatchUser(u.id, body);
      users.setData((list) => (list ?? []).map((x) => (x.id === updated.id ? updated : x)));
      if (msg) setNotice(msg);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Update failed");
    }
  }

  async function create(e: FormEvent) {
    e.preventDefault();
    setCreating(true);
    setActionError(null);
    setNotice(null);
    try {
      const u = await adminCreateUser(form);
      users.setData((list) => [...(list ?? []), u]);
      setForm({ email: "", full_name: "", password: "", role: form.role });
      setNotice(`Created ${u.email}.`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not create user");
    } finally {
      setCreating(false);
    }
  }

  const roleNames = roles.data?.map((r) => r.name) ?? ["viewer", "analyst", "admin"];

  return (
    <div className="space-y-6">
      {users.error && <ErrorNote error={users.error} onRetry={users.reload} />}
      {actionError && <ErrorNote error={actionError} />}
      {notice && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">{notice}</p>}
      {users.loading && !users.data && <Spinner />}

      {users.data && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-100 text-xs uppercase text-slate-500 dark:bg-slate-800">
              <tr>
                <th className="px-3 py-2">User</th><th className="px-3 py-2">Role</th><th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Created</th><th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {users.data.map((u) => {
                const self = u.id === me?.id;
                return (
                  <tr key={u.id} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="px-3 py-2">
                      <div className="font-medium">{u.email}{self && <span className="ml-2 text-xs text-slate-500">(you)</span>}</div>
                      {u.full_name && <div className="text-xs text-slate-500">{u.full_name}</div>}
                    </td>
                    <td className="px-3 py-2">
                      <select aria-label={`Role for ${u.email}`} className={inputCls} value={u.role} disabled={self}
                        title={self ? "You can't change your own role" : undefined}
                        onChange={(e) => void patch(u, { role: e.target.value }, `${u.email} is now ${e.target.value}.`)}>
                        {roleNames.map((r) => <option key={r}>{r}</option>)}
                      </select>
                    </td>
                    <td className="px-3 py-2"><Badge tone={u.is_active ? "green" : "red"}>{u.is_active ? "active" : "deactivated"}</Badge></td>
                    <td className="px-3 py-2 text-xs text-slate-500">{fmtTime(u.created_at)}</td>
                    <td className="space-x-2 whitespace-nowrap px-3 py-2 text-right">
                      <button className={btnGhost} disabled={self} title={self ? "You can't deactivate yourself" : undefined}
                        onClick={() => void patch(u, { is_active: !u.is_active })}>
                        {u.is_active ? "Deactivate" : "Reactivate"}
                      </button>
                      <button className={btnGhost} onClick={() => {
                        const pw = window.prompt(`New password for ${u.email} (min 8 characters):`);
                        if (pw) void patch(u, { password: pw }, `Password reset for ${u.email}.`);
                      }}>Reset password</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <form onSubmit={create} className="space-y-3 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
        <h2 className="text-sm font-semibold">Add a user</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <input className={inputCls} type="email" required placeholder="Email" aria-label="New user email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <input className={inputCls} placeholder="Full name (optional)" aria-label="New user name" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          <input className={inputCls} type="password" required minLength={8} placeholder="Password (min 8 characters)" aria-label="New user password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <select className={inputCls} aria-label="New user role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            {roleNames.map((r) => <option key={r}>{r}</option>)}
          </select>
        </div>
        <button disabled={creating} className={btnPrimary}>{creating ? "Creating…" : "Create user"}</button>
      </form>
    </div>
  );
}
