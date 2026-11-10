import { lazy, Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  resumeThread,
  streamThread,
  submitQuery,
  type ApprovalRequest,
  type QueryResult,
  type StreamEvent,
} from "../lib/api";
import ApprovalCard from "./ApprovalCard";
import ResultsTable from "./ResultsTable";
import { btnGhost, btnPrimary, inputCls, Spinner } from "./ui";

const ChartView = lazy(() => import("./ChartView")); // keeps Recharts out of the initial bundle

type Phase = "running" | "awaiting" | "done" | "failed";

interface Turn {
  id: number;
  question: string;
  threadId?: string;
  phase: Phase;
  steps: string[];
  approval?: ApprovalRequest;
  result?: QueryResult;
  failure?: string;
}

const STEP_LABEL: Record<string, string> = {
  schema_retriever: "Finding relevant tables",
  sql_generator: "Writing SQL",
  safety_validator: "Checking safety",
  repair: "Fixing the query",
  hitl_gate: "Recording your decision",
  sandboxed_executor: "Running in sandbox",
  result_sanity: "Checking results",
  insight_chart: "Summarising",
};

const EXAMPLES = [
  "How many customers are in each country?",
  "What is the total revenue for each product category?",
  "Which customer placed the most orders? Return the customer's name and the number of orders.",
];

export default function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [starting, setStarting] = useState(false);
  const conversationId = useRef(crypto.randomUUID());
  const nextId = useRef(1);
  const [params, setParams] = useSearchParams();
  const openThread = params.get("thread");
  const opened = useRef<string | null>(null);

  const patch = useCallback(
    (id: number, p: Partial<Turn> | ((t: Turn) => Partial<Turn>)) =>
      setTurns((ts) => ts.map((t) => (t.id === id ? { ...t, ...(typeof p === "function" ? p(t) : p) } : t))),
    [],
  );

  const handleEvent = useCallback(
    (id: number, e: StreamEvent) => {
      if (e.event === "step") {
        const label = STEP_LABEL[e.data.node] ?? e.data.node;
        patch(id, (t) => ({ steps: [...t.steps, label] }));
      } else if (e.event === "interrupt") {
        patch(id, { phase: "awaiting", approval: e.data, question: e.data.question, result: undefined });
      } else if (e.event === "result") {
        patch(id, { phase: "done", approval: undefined, result: e.data, question: e.data.question ?? "" });
      } else if (e.event === "error") {
        patch(id, { phase: "failed", approval: undefined, failure: e.data.message });
      }
    },
    [patch],
  );

  const drive = useCallback(
    async (id: number, run: (on: (e: StreamEvent) => void) => Promise<void>) => {
      try {
        await run((e) => handleEvent(id, e));
      } catch (err) {
        patch(id, { phase: "failed", failure: err instanceof Error ? err.message : "Something went wrong" });
      }
    },
    [handleEvent, patch],
  );

  // Open an existing thread (from the History page): replays its result or its pending approval card.
  useEffect(() => {
    if (!openThread || opened.current === openThread) return;
    opened.current = openThread;
    const id = nextId.current++;
    setTurns((t) => [...t, { id, question: "Loading saved query…", threadId: openThread, phase: "running", steps: [] }]);
    setParams({}, { replace: true });
    void drive(id, (on) => streamThread(openThread, on));
  }, [openThread, drive, setParams]);

  async function ask(q: string) {
    q = q.trim();
    if (q.length < 3 || starting) return;
    const id = nextId.current++;
    setTurns((t) => [...t, { id, question: q, phase: "running", steps: [] }]);
    setQuestion("");
    setStarting(true);
    try {
      const threadId = await submitQuery(q, conversationId.current);
      patch(id, { threadId });
      await drive(id, (on) => streamThread(threadId, on));
    } catch (err) {
      patch(id, { phase: "failed", failure: err instanceof Error ? err.message : "Something went wrong" });
    } finally {
      setStarting(false);
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void ask(question);
  };

  async function decide(turn: Turn, action: "approve" | "reject" | "edit", sql?: string) {
    if (!turn.threadId) return;
    patch(turn.id, { phase: "running" });
    await drive(turn.id, (on) => resumeThread(turn.threadId!, action, sql, on));
  }

  function newChat() {
    setTurns([]);
    conversationId.current = crypto.randomUUID();
  }

  return (
    <div className="space-y-6">
      {turns.length === 0 && (
        <div className="space-y-3 py-8 text-center">
          <p className="text-sm text-slate-500">Ask a question about your data in plain English.</p>
          <div className="flex flex-wrap justify-center gap-2">
            {EXAMPLES.map((ex) => (
              <button key={ex} onClick={() => void ask(ex)} className="rounded-full border border-slate-300 px-3 py-1 text-xs hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800">
                {ex}
              </button>
            ))}
          </div>
        </div>
      )}

      {turns.map((t) => (
        <section key={t.id} className="space-y-3">
          <div className="ml-auto w-fit max-w-[85%] rounded-lg bg-slate-900 px-3 py-2 text-sm text-white dark:bg-slate-100 dark:text-slate-900">
            {t.question}
          </div>

          {t.phase === "running" && (
            <div aria-live="polite">
              <Spinner label={t.steps.length ? `${t.steps[t.steps.length - 1]}…` : "Starting…"} />
            </div>
          )}
          {t.phase === "failed" && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{t.failure}</p>}

          {t.phase === "awaiting" && t.approval && (
            <ApprovalCard key={t.approval.sql} request={t.approval} busy={false} onDecide={(a, s) => decide(t, a, s)} />
          )}

          {t.phase === "done" && t.result && (
            <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              {t.result.error && (
                <p role="alert" className={`text-sm ${t.result.status === "rejected" ? "text-slate-600 dark:text-slate-400" : "text-red-600 dark:text-red-400"}`}>
                  {t.result.error}
                </p>
              )}
              {t.result.insight && <p className="text-sm">{t.result.insight}</p>}
              {t.result.warnings.map((w) => (
                <p key={w} className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                  {w}
                </p>
              ))}
              {t.result.sql && (
                <details open={t.result.status === "error"}>
                  <summary className="cursor-pointer text-xs font-medium text-slate-500">
                    SQL{t.result.attempts > 0 ? ` · auto-repaired ×${t.result.attempts}` : ""}
                  </summary>
                  <pre className="mt-1 overflow-x-auto rounded-md bg-slate-100 p-3 text-xs dark:bg-slate-800">{t.result.sql}</pre>
                </details>
              )}
              {t.result.status === "ok" && t.result.chart && (
                <Suspense fallback={<Spinner label="Loading chart…" />}>
                  <ChartView result={t.result} />
                </Suspense>
              )}
              {t.result.status === "ok" && <ResultsTable result={t.result} />}
            </div>
          )}
        </section>
      ))}

      <form onSubmit={onSubmit} className="sticky bottom-4 flex gap-2 rounded-lg bg-slate-50/90 py-2 backdrop-blur dark:bg-slate-950/90">
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask a question about your data…"
          aria-label="Your question"
          maxLength={1000}
          className={`${inputCls} flex-1`}
        />
        <button disabled={starting || question.trim().length < 3} className={btnPrimary}>
          {starting ? "Running…" : "Ask"}
        </button>
        {turns.length > 0 && (
          <button type="button" onClick={newChat} className={btnGhost}>
            New chat
          </button>
        )}
      </form>
    </div>
  );
}
