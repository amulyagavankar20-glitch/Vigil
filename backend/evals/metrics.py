"""Result-set comparison for execution accuracy.

Deliberately lenient about things that don't change the answer (row order unless the question asks for ordering,
column order, numeric formatting to 2 decimals, Decimal vs float, date objects vs ISO strings) and strict about
everything else (extra/missing columns or rows, different values).
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from decimal import Decimal
from typing import Any, Iterable, Sequence

_NUM = re.compile(r"^-?\d+(\.\d+)?$")


def normalize(v: Any) -> Any:
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float, Decimal)):
        return round(float(v), 2)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, str):
        s = v.strip()
        return round(float(s), 2) if _NUM.match(s) else s
    return str(v)


def _row(r: Iterable[Any]) -> tuple:
    return tuple(normalize(v) for v in r)


def _key(r: tuple) -> tuple:
    """Order-insensitive within a row, so (name, price) == (price, name)."""
    return tuple(sorted(repr(v) for v in r))


def results_match(pred: Sequence[Sequence[Any]], gold: Sequence[Sequence[Any]], ordered: bool = False) -> bool:
    p, g = [_row(r) for r in pred], [_row(r) for r in gold]
    if len(p) != len(g):
        return False
    if p and g and len(p[0]) != len(g[0]):
        return False
    if ordered:
        return p == g or [_key(r) for r in p] == [_key(r) for r in g]
    return Counter(map(_key, p)) == Counter(map(_key, g))


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    k = max(0, min(len(xs) - 1, math.ceil(q * len(xs)) - 1))
    return float(xs[k])
