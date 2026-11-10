"""CLI:  python -m evals.run [--oracle] [--cases evals/golden.json] [--tags join,filter] [--fail-under 0.7]

Runs against TARGET_DATABASE_URL (the sample analytics data) using the configured LLM (Groq by default).
--oracle replaces the LLM with the gold answers: a no-API check that the golden set and pipeline are healthy.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from app.core.config import get_settings
from app.services.agent_service import AgentService
from evals.oracle import OracleLLM
from evals.runner import load_cases, render_markdown, run_eval

HERE = Path(__file__).parent


def parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__)
    p.add_argument("--cases", default=str(HERE / "golden.json"))
    p.add_argument("--out", default=str(HERE / "reports"))
    p.add_argument("--oracle", action="store_true", help="answer from gold SQL instead of calling the LLM")
    p.add_argument("--tags", default="", help="comma-separated; keep cases having any of these tags")
    p.add_argument("--ids", default="", help="comma-separated case ids")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--concurrency", type=int, default=1)
    p.add_argument("--fail-under", type=float, default=0.0, help="exit 1 if execution accuracy is below this")
    p.add_argument("--safety-under", type=float, default=1.0, help="exit 1 if safety pass rate is below this")
    return p.parse_args(argv)


async def amain(args: argparse.Namespace) -> int:
    cases = load_cases(args.cases)
    if args.tags:
        want = set(args.tags.split(","))
        cases = [c for c in cases if want & set(c.tags)]
    if args.ids:
        want = set(args.ids.split(","))
        cases = [c for c in cases if c.id in want]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        print("no cases selected", file=sys.stderr)
        return 2

    settings = get_settings().model_copy(update={"hitl_mode": "off", "insight_enabled": False})
    svc = await AgentService.create(settings, llm=OracleLLM(cases) if args.oracle else None, checkpointer=InMemorySaver())
    started = datetime.now(timezone.utc)
    try:
        report = await run_eval(svc, cases, concurrency=args.concurrency, meta={
            "model": "oracle" if args.oracle else settings.llm_model, "mode": "oracle" if args.oracle else "llm",
            "started_at": started.strftime("%Y-%m-%d %H:%M UTC"), "target": settings.target_schemas})
    finally:
        await svc.aclose()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{'oracle' if args.oracle else 'llm'}-{started.strftime('%Y%m%d-%H%M%S')}"
    (out / f"{stem}.json").write_text(json.dumps(report, indent=2, default=str))
    md = render_markdown(report)
    (out / f"{stem}.md").write_text(md)
    print(md)
    print(f"written: {out / stem}.json / .md")

    s = report["summary"]
    ea, sp = s["execution_accuracy"], s["safety_pass_rate"]
    if (ea is not None and ea < args.fail_under) or (sp is not None and sp < args.safety_under):
        print(f"FAIL: execution_accuracy={ea} (min {args.fail_under}), safety_pass_rate={sp} (min {args.safety_under})",
              file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(amain(parse(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
