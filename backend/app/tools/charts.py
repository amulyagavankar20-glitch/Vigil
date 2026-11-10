"""Deterministic chart suggestion from a result set (JSON-friendly rows)."""
from __future__ import annotations

import re
from typing import Any

_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([T ]\d{2}:\d{2}.*)?$")
MAX_CATEGORIES = 30


def _kind(values: list[Any]) -> str:
    sample = next((v for v in values if v is not None), None)
    if sample is None or isinstance(sample, bool):
        return "other"
    if isinstance(sample, (int, float)):
        return "numeric"
    if isinstance(sample, str):
        if _DATE.match(sample):
            return "temporal"
        try:  # Decimals arrive as strings after JSON encoding
            float(sample)
            return "numeric_str"
        except ValueError:
            return "categorical"
    return "other"


def _is_id(name: str) -> bool:
    n = name.lower()
    return n == "id" or n.endswith("_id")


def suggest_chart(columns: list[str], rows: list[list[Any]]) -> dict | None:
    if len(rows) < 2 or len(columns) < 2:
        return None
    kinds = [_kind([r[i] for r in rows]) for i in range(len(columns))]
    numeric = [i for i, k in enumerate(kinds) if k in ("numeric", "numeric_str")]
    measures = [i for i in numeric if not _is_id(columns[i])] or numeric
    if not measures:
        return None

    first = 0
    if kinds[first] == "temporal":
        ys = [i for i in measures if i != first][:3]
        if ys:
            return {"type": "line", "x": columns[first], "y": [columns[i] for i in ys]}

    dim = next((i for i, k in enumerate(kinds) if k in ("categorical", "temporal")), None)
    if dim is not None:
        ys = [i for i in measures if i != dim][:3]
        if ys and len(rows) <= MAX_CATEGORIES:
            kind = "line" if kinds[dim] == "temporal" else "bar"
            return {"type": kind, "x": columns[dim], "y": [columns[i] for i in ys]}
        return None

    if len(measures) >= 2 and len(rows) >= 3:
        return {"type": "scatter", "x": columns[measures[0]], "y": [columns[measures[1]]]}
    return None
