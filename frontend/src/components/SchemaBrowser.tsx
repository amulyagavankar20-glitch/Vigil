import { fetchSchema } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { ErrorNote, Spinner } from "./ui";

export default function SchemaBrowser() {
  const { data: tables, error, loading, reload } = useAsync(fetchSchema, []);

  return (
    <aside className="space-y-2 text-sm" aria-label="Schema browser">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Tables you can query</h2>
      {loading && <Spinner />}
      {error && <ErrorNote error={error} onRetry={reload} />}
      {tables?.length === 0 && <p className="text-slate-500">Your role has no table access yet. Ask an admin.</p>}
      {tables?.map((t) => (
        <details key={`${t.schema_name}.${t.name}`} className="rounded-md border border-slate-200 px-2 py-1 dark:border-slate-800">
          <summary className="cursor-pointer font-medium">
            {t.schema_name}.{t.name}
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
