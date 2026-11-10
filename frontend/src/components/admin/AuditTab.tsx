import { useState } from "react";
import { adminAudit, adminAuditActions } from "../../lib/api";
import { useAsync } from "../../hooks/useAsync";
import { Badge, ErrorNote, fmtTime, inputCls, Pagination, Spinner } from "../ui";

const LIMIT = 25;

function tone(action: string) {
  if (/failed|denied|rejected/.test(action)) return "red" as const;
  if (action.startsWith("hitl_")) return "amber" as const;
  if (action === "query_executed" || action === "login") return "green" as const;
  return "slate" as const;
}

export default function AuditTab() {
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);
  const actions = useAsync(adminAuditActions, []);
  const page = useAsync(() => adminAudit({ action, limit: LIMIT, offset }), [action, offset]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <select aria-label="Filter by action" className={inputCls} value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }}>
          <option value="">All actions</option>
          {actions.data?.map((a) => <option key={a}>{a}</option>)}
        </select>
        <button className="text-sm underline underline-offset-2" onClick={page.reload}>Refresh</button>
      </div>
      {page.error && <ErrorNote error={page.error} onRetry={page.reload} />}
      {page.loading && !page.data && <Spinner />}
      {page.data && (
        <>
          <div className={`overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 ${page.loading ? "opacity-60" : ""}`}>
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-100 text-xs uppercase text-slate-500 dark:bg-slate-800">
                <tr><th className="px-3 py-2">When</th><th className="px-3 py-2">Who</th><th className="px-3 py-2">Action</th><th className="px-3 py-2">Details</th></tr>
              </thead>
              <tbody>
                {page.data.items.length === 0 && (
                  <tr><td colSpan={4} className="px-3 py-8 text-center text-slate-500">No audit entries match.</td></tr>
                )}
                {page.data.items.map((a) => (
                  <tr key={a.id} className="border-t border-slate-100 align-top dark:border-slate-800">
                    <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">{fmtTime(a.created_at)}</td>
                    <td className="px-3 py-2 text-xs">{a.user_email ?? <span className="text-slate-400">unknown</span>}{a.ip && <div className="text-slate-400">{a.ip}</div>}</td>
                    <td className="px-3 py-2"><Badge tone={tone(a.action)}>{a.action}</Badge></td>
                    <td className="px-3 py-2">
                      {Object.keys(a.detail).length > 0 && (
                        <details>
                          <summary className="cursor-pointer text-xs text-slate-500">{Object.keys(a.detail).join(", ")}</summary>
                          <pre className="mt-1 max-w-xl overflow-x-auto whitespace-pre-wrap rounded-md bg-slate-100 p-2 text-xs dark:bg-slate-800">{JSON.stringify(a.detail, null, 2)}</pre>
                        </details>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination total={page.data.total} offset={offset} limit={LIMIT} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
