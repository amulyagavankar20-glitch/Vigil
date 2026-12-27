import type { QueryResult } from "../lib/api";

function fmt(v: unknown): string {
  if (v === null || v === undefined) return "NULL";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export default function ResultsTable({ result }: { result: QueryResult }) {
  if (!result.columns.length) return null;
  return (
    <div>
      <div className="max-h-96 overflow-auto rounded-2xl border border-slate-200/80 bg-white/70 dark:border-slate-800 dark:bg-slate-950/30">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-moss-50 text-moss-900 dark:bg-slate-800 dark:text-moss-100">
            <tr>
              {result.columns.map((c) => (
                <th key={c} className="whitespace-nowrap px-3 py-2 font-medium">{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.rows.map((row, i) => (
              <tr key={i} className={`border-t border-slate-100 transition-colors hover:bg-moss-50/70 dark:border-slate-800 dark:hover:bg-moss-900/10 ${i % 2 ? "bg-slate-50/50 dark:bg-slate-900/40" : ""}`}>
                {row.map((cell, j) => (
                  <td key={j} className={`whitespace-nowrap px-3 py-2 ${cell === null ? "text-slate-400 italic" : ""}`}>
                    {fmt(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        {result.row_count} row{result.row_count === 1 ? "" : "s"}
        {result.truncated ? " (truncated at the row limit)" : ""}
        {result.elapsed_ms != null ? ` · ${result.elapsed_ms} ms` : ""}
      </p>
    </div>
  );
}
