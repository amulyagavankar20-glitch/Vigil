import { useState } from "react";
import type { ApprovalRequest } from "../lib/api";

const LEVEL_STYLE = {
  low: "bg-moss-100 text-moss-900 dark:bg-moss-900/50 dark:text-moss-100",
  medium: "bg-saffron-100 text-saffron-700 dark:bg-saffron-700/20 dark:text-saffron-100",
  high: "bg-clay-100 text-clay-700 dark:bg-clay-700/20 dark:text-orange-200",
} as const;

interface Props {
  request: ApprovalRequest;
  busy: boolean;
  onDecide: (action: "approve" | "reject" | "edit", sql?: string) => void;
}

export default function ApprovalCard({ request, busy, onDecide }: Props) {
  const [sql, setSql] = useState(request.sql);
  const edited = sql.trim() !== request.sql.trim();
  const { risk } = request;

  return (
    <div className="space-y-3 rounded-2xl border border-[#eed9a3] bg-[#fffaf0] p-4 shadow-sm sm:p-5 dark:border-amber-800 dark:bg-amber-950/25">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Review before running</h3>
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${LEVEL_STYLE[risk.level]}`}>
          {risk.level} risk · {risk.score.toFixed(2)}
        </span>
      </div>

      {request.attempts > 0 && (
        <p className="text-xs text-slate-600 dark:text-slate-400">
          Revised automatically after an error (attempt {request.attempts}).
        </p>
      )}

      <textarea
        value={sql}
        onChange={(e) => setSql(e.target.value)}
        spellCheck={false}
        rows={Math.min(12, Math.max(4, sql.split("\n").length + 1))}
        aria-label="SQL to run"
        className="w-full rounded-xl border border-slate-200 bg-white p-3 font-mono text-xs outline-none focus:border-moss-500 focus:ring-2 focus:ring-moss-100 dark:border-slate-700 dark:bg-slate-950 dark:focus:ring-moss-900"
      />

      <ul className="list-disc space-y-0.5 pl-5 text-xs text-slate-700 dark:text-slate-300">
        {risk.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      <p className="text-xs text-slate-500">Tables: {request.tables.join(", ") || "—"}</p>

      <div className="flex flex-wrap gap-2">
        <button
          disabled={busy || edited}
          onClick={() => onDecide("approve")}
          className="rounded-xl bg-moss-700 px-3.5 py-2 text-sm font-semibold text-white transition hover:bg-moss-900 disabled:opacity-50 dark:bg-moss-500 dark:text-slate-950"
          title={edited ? "You changed the SQL. Use “Run edited SQL”." : undefined}
        >
          Approve & run
        </button>
        <button
          disabled={busy || !edited || sql.trim().length === 0}
          onClick={() => onDecide("edit", sql)}
          className="rounded-xl bg-plum-500 px-3.5 py-2 text-sm font-semibold text-white transition hover:bg-plum-700 disabled:opacity-50"
        >
          Run edited SQL
        </button>
        <button
          disabled={busy}
          onClick={() => onDecide("reject")}
          className="rounded-xl border border-slate-300 px-3.5 py-2 text-sm font-medium transition hover:border-clay-500 hover:bg-clay-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Reject
        </button>
      </div>
      <p className="text-xs text-slate-500">Edited SQL is checked again by the safety validator before it runs.</p>
    </div>
  );
}
