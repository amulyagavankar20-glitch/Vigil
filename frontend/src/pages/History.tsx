import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { fetchHistory } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { Badge, btnGhost, ErrorNote, fmtTime, inputCls, Pagination, Spinner, statusTone } from "../components/ui";

const LIMIT = 15;
const STATUSES = ["ok", "error", "rejected", "awaiting_approval", "pending"];

export default function History() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebounced(q);
      setOffset(0);
    }, 300);
    return () => clearTimeout(t);
  }, [q]);

  const { data, error, loading, reload } = useAsync(
    () => fetchHistory({ scope, status, q: debounced, limit: LIMIT, offset }),
    [scope, status, debounced, offset],
  );

  return (
    <main className="space-y-4 py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-semibold">Query history</h1>
        <div className="flex flex-wrap items-center gap-2">
          {user?.role === "admin" && (
            <select aria-label="Scope" className={inputCls} value={scope} onChange={(e) => { setScope(e.target.value as "mine" | "all"); setOffset(0); }}>
              <option value="mine">My queries</option>
              <option value="all">All users</option>
            </select>
          )}
          <select aria-label="Status" className={inputCls} value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
            <option value="">Any status</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
          </select>
          <input aria-label="Search questions" className={inputCls} placeholder="Search questions…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>

      {error && <ErrorNote error={error} onRetry={reload} />}
      {loading && !data && <Spinner />}

      {data && (
        <>
          {data.items.length === 0 ? (
            <p className="py-10 text-center text-sm text-slate-500">
              {status || debounced ? "No queries match those filters." : "No queries yet. Ask something on the Ask page."}
            </p>
          ) : (
            <ul className={`divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900 ${loading ? "opacity-60" : ""}`}>
              {data.items.map((h) => (
                <li key={h.id} className="space-y-1.5 px-4 py-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="text-sm font-medium">{h.question}</p>
                    <div className="flex items-center gap-2">
                      <Badge tone={statusTone(h.status)}>{h.status.replace("_", " ")}</Badge>
                      {h.user_id === user?.id && (
                        <button className={btnGhost} onClick={() => navigate(`/?thread=${encodeURIComponent(h.thread_id)}`)}>
                          {h.status === "awaiting_approval" ? "Review" : "Open"}
                        </button>
                      )}
                    </div>
                  </div>
                  <p className="text-xs text-slate-500">
                    {fmtTime(h.created_at)}
                    {h.user_email && ` · ${h.user_email}`}
                    {h.row_count !== null && ` · ${h.row_count} row${h.row_count === 1 ? "" : "s"}`}
                  </p>
                  {h.error && <p className="text-xs text-red-600 dark:text-red-400">{h.error}</p>}
                  {h.sql && (
                    <details>
                      <summary className="cursor-pointer text-xs text-slate-500">SQL</summary>
                      <pre className="mt-1 overflow-x-auto rounded-md bg-slate-100 p-2 text-xs dark:bg-slate-800">{h.sql}</pre>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          )}
          <Pagination total={data.total} offset={offset} limit={LIMIT} onChange={setOffset} />
        </>
      )}
    </main>
  );
}
