"""Heuristic risk score for a *validated* query. Shown on the approval card; may gate HITL in "risky" mode.

Deterministic on purpose: the same SQL always gets the same score and reasons.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import sqlglot
from sqlglot import exp


@dataclass
class RiskAssessment:
    score: float
    level: str  # low | medium | high
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _level(score: float) -> str:
    return "low" if score < 0.3 else "medium" if score < 0.6 else "high"


def assess_risk(sql: str) -> RiskAssessment:
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except sqlglot.errors.SqlglotError:
        return RiskAssessment(1.0, "high", ["Could not analyse query structure."])

    score = 0.0
    reasons: list[str] = []

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables = {t.name.lower() for t in tree.find_all(exp.Table) if t.name.lower() not in cte_names}
    if len(tables) >= 4:
        score += 0.3
        reasons.append(f"Touches {len(tables)} tables.")
    elif len(tables) == 3:
        score += 0.15
        reasons.append("Joins 3 tables.")

    for join in tree.find_all(exp.Join):
        kind = (join.args.get("kind") or "").upper()
        if kind == "CROSS" or (not join.args.get("on") and not join.args.get("using") and kind != "NATURAL"):
            score += 0.4
            reasons.append("Join without a join condition (possible cartesian product).")
            break

    if any(isinstance(s, exp.Star) for s in tree.find_all(exp.Star)) and not tree.find(exp.Count):
        score += 0.1
        reasons.append("Selects all columns (SELECT *).")

    has_agg = tree.find(exp.AggFunc) is not None or tree.args.get("group") is not None
    if tree.find(exp.Where) is None and not has_agg:
        score += 0.15
        reasons.append("No filter or aggregation: returns raw rows.")

    subqueries = len(list(tree.find_all(exp.Subquery)))
    if subqueries >= 2:
        score += 0.15
        reasons.append(f"{subqueries} nested subqueries.")

    if tree.find(exp.Window) is not None:
        score += 0.1
        reasons.append("Uses window functions.")

    if not reasons:
        reasons.append("Simple read-only query within your permissions.")
    score = round(min(score, 1.0), 2)
    return RiskAssessment(score, _level(score), reasons)
