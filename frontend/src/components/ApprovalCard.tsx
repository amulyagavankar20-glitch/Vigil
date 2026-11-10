import { useState } from "react";
import type { ApprovalRequest } from "../lib/api";

const LEVEL_STYLE = {
  low: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
  medium: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  high: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300",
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
    <div className="space-y-3 rounded-lg border-2 border-amber-300 bg-amber-50 p-4 dark:border-amber-700 dark:bg-amber-950/30">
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
        className="w-full rounded-md border border-slate-300 bg-white p-3 font-mono text-xs outline-none focus:border-slate-500 dark:border-slate-700 dark:bg-slate-900"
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
          className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
          title={edited ? "You changed the SQL. Use “Run edited SQL”." : undefined}
        >
          Approve & run
        </button>
        <button
          disabled={busy || !edited || sql.trim().length === 0}
          onClick={() => onDecide("edit", sql)}
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900"
        >
          Run edited SQL
        </button>
        <button
          disabled={busy}
          onClick={() => onDecide("reject")}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Reject
        </button>
      </div>
      <p className="text-xs text-slate-500">Edited SQL is checked again by the safety validator before it runs.</p>
    </div>
  );
}
