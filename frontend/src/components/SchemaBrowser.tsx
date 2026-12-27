import { fetchSchema } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { ErrorNote, Spinner } from "./ui";

export default function SchemaBrowser() {
  const { data: tables, error, loading, reload } = useAsync(fetchSchema, []);

  return (
    <aside className="h-fit space-y-3 rounded-2xl border border-white/80 bg-white/75 p-4 text-sm shadow-sm backdrop-blur dark:border-slate-800 dark:bg-slate-900/70 lg:sticky lg:top-20" aria-label="Schema browser">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-bold uppercase tracking-[.14em] text-moss-700 dark:text-moss-100">Schema map</h2>
        {tables && <span className="rounded-full bg-moss-50 px-2 py-0.5 text-[10px] font-semibold text-moss-900 dark:bg-moss-900/40 dark:text-moss-100">{tables.length} tables</span>}
      </div>
      <p className="text-xs text-slate-500">Tables available to your role</p>
      {loading && <Spinner />}
      {error && <ErrorNote error={error} onRetry={reload} />}
      {tables?.length === 0 && <p className="text-slate-500">Your role has no table access yet. Ask an admin.</p>}
      {tables?.map((t) => (
        <details key={`${t.schema_name}.${t.name}`} className="group rounded-xl border border-slate-200/80 bg-white/70 px-3 py-2 transition open:border-moss-500/50 open:bg-moss-50/60 dark:border-slate-800 dark:bg-slate-950/30 dark:open:bg-moss-900/10">
          <summary className="cursor-pointer list-none font-semibold marker:hidden">
            {t.schema_name}.{t.name}
            <span className="float-right text-slate-400 transition group-open:rotate-45">+</span>
          </summary>
          {t.comment && <p className="mt-1 text-xs text-slate-500">{t.comment}</p>}
          <ul className="mt-1 space-y-0.5 text-xs">
            {t.columns.map((c) => (
              <li key={c.name} className="flex justify-between gap-2">
                <span>{c.name}</span>
                <span className="text-slate-400">{c.type}</span>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </aside>
  );
}
