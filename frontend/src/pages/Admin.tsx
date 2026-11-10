import { useState } from "react";
import AccessTab from "../components/admin/AccessTab";
import AuditTab from "../components/admin/AuditTab";
import DatabaseTab from "../components/admin/DatabaseTab";
import UsersTab from "../components/admin/UsersTab";

const TABS = [
  { id: "users", label: "Users", view: <UsersTab /> },
  { id: "access", label: "Role access", view: <AccessTab /> },
  { id: "database", label: "Database", view: <DatabaseTab /> },
  { id: "audit", label: "Audit log", view: <AuditTab /> },
] as const;

export default function Admin() {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("users");
  return (
    <main className="space-y-4 py-6">
      <h1 className="text-lg font-semibold">Administration</h1>
      <div role="tablist" className="flex gap-1 border-b border-slate-200 dark:border-slate-800">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm ${tab === t.id ? "border-slate-900 font-medium dark:border-slate-100" : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"}`}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel">{TABS.find((t) => t.id === tab)!.view}</div>
    </main>
  );
}
