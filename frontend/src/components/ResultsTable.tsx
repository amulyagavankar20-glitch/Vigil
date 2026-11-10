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
      <div className="max-h-96 overflow-auto rounded-md border border-slate-200 dark:border-slate-800">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800">
            <tr>
              {result.columns.map((c) => (
                <th key={c} className="whitespace-nowrap px-3 py-2 font-medium">{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.rows.map((row, i) => (
              <tr key={i} className="border-t border-slate-100 dark:border-slate-800">
                {row.map((cell, j) => (
                  <td key={j} className={`whitespace-nowrap px-3 py-1.5 ${cell === null ? "text-slate-400" : ""}`}>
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
