import type { ReactNode } from "react";

export const inputCls =
  "rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-moss-500 focus:ring-2 focus:ring-moss-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-moss-900";
export const btnPrimary =
  "rounded-xl bg-moss-700 px-4 py-2 text-sm font-semibold text-white shadow-sm shadow-moss-900/10 transition hover:-translate-y-px hover:bg-moss-900 disabled:translate-y-0 disabled:opacity-50 dark:bg-moss-500 dark:text-slate-950 dark:hover:bg-moss-100";
export const btnGhost =
  "rounded-xl border border-slate-200 bg-white/70 px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:border-moss-500 hover:bg-moss-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900/70 dark:text-slate-300 dark:hover:border-moss-500 dark:hover:bg-slate-800";

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-sm text-slate-500">
      <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-moss-100 border-t-moss-700 dark:border-slate-700 dark:border-t-moss-300" />
      {label}
    </span>
  );
}

export function ErrorNote({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
      <span>{error}</span>
      {onRetry && (
        <button onClick={onRetry} className="underline underline-offset-2">
          Try again
        </button>
      )}
    </div>
  );
}

const TONES = {
  green: "bg-moss-100 text-moss-900 dark:bg-moss-900/60 dark:text-moss-100",
  red: "bg-clay-100 text-clay-700 dark:bg-clay-700/20 dark:text-orange-200",
  amber: "bg-saffron-100 text-saffron-700 dark:bg-saffron-700/20 dark:text-saffron-100",
  slate: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
} as const;

export function Badge({ tone = "slate", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return <span className={`inline-block whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>{children}</span>;
}

export function Pagination({
  total, offset, limit, onChange,
}: { total: number; offset: number; limit: number; onChange: (offset: number) => void }) {
  if (total <= limit) return <p className="text-xs text-slate-500">{total} total</p>;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.ceil(total / limit);
  return (
    <div className="flex items-center gap-3 text-sm">
      <button className={btnGhost} disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
        Previous
      </button>
      <span className="text-slate-500">
        Page {page} of {pages} · {total} total
      </span>
      <button className={btnGhost} disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
        Next
      </button>
    </div>
  );
}

export const fmtTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function statusTone(status: string): keyof typeof TONES {
  if (status === "ok") return "green";
  if (status === "error") return "red";
  if (status === "awaiting_approval") return "amber";
  return "slate";
}
