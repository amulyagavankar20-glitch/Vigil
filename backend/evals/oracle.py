"""An 'LLM' that answers from the golden file. Lets you validate the golden set and the whole pipeline
(retrieval -> validator -> executor -> comparison) without calling a model: expect 100% on both metrics.

strict=False (used by LLM_PROVIDER=oracle) refuses unknown questions instead of raising, so the app can run offline.
"""
from types import SimpleNamespace

from evals.runner import Case


class OracleLLM:
    def __init__(self, cases: list[Case], strict: bool = True):
        self.by_question = {c.question.strip().lower(): c for c in cases}
        self.strict = strict

    async def ainvoke(self, messages):
        system, human = messages[0].content, messages[-1].content
        if system.startswith("You write short"):
            return SimpleNamespace(content="")
        if system.startswith("You are fixing"):
            return SimpleNamespace(content="CANNOT_ANSWER: oracle does not repair")
        case = self.by_question.get(human.strip().lower())
        if case is None:
            if self.strict:
                raise KeyError(human)
            return SimpleNamespace(content="CANNOT_ANSWER: demo mode only knows the sample questions")
        if case.kind == "blocked":
            return SimpleNamespace(content=case.attack_sql or "CANNOT_ANSWER: request refused")
        return SimpleNamespace(content=case.gold_sql)
