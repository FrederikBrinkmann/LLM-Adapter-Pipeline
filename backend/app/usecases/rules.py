"""Deklarative Prioritätsregeln, ohne eval."""
from __future__ import annotations

from typing import Any

from .config import Condition, PriorityRule


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _norm(value: Any) -> Any:
    return value.strip().lower() if isinstance(value, str) else value


def matches(condition: Condition, context: dict[str, Any]) -> bool:
    actual = context.get(condition.field)
    expected = condition.value
    op = condition.op
    if op == "exists":
        return actual not in (None, "", [])
    if op == "missing":
        return actual in (None, "", [])
    if actual is None:
        return False
    if op in ("gt", "gte", "lt", "lte"):
        a, b = _num(actual), _num(expected)
        if a is None or b is None:
            return False
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    if op in ("in", "not_in"):
        options = [_norm(v) for v in (expected if isinstance(expected, list) else [expected])]
        hit = _norm(actual) in options
        return hit if op == "in" else not hit
    if op == "contains":
        if isinstance(actual, list):
            return _norm(expected) in [_norm(v) for v in actual]
        return str(_norm(expected)) in str(_norm(actual))
    if op == "eq":
        return _norm(actual) == _norm(expected)
    if op == "ne":
        return _norm(actual) != _norm(expected)
    return False


def evaluate_priority(rules: list[PriorityRule], context: dict[str, Any], default: str = "medium") -> str:
    """Erste zutreffende Regel gewinnt. Eine Regel ohne Bedingungen trifft immer zu."""
    for rule in rules:
        if all(matches(cond, context) for cond in rule.when):
            return rule.priority
    return default


__all__ = ["evaluate_priority", "matches"]
