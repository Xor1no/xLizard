"""Commit-friendly violation baseline with value ratcheting."""

from __future__ import annotations

import json
import math
import posixpath
from collections.abc import Iterable, Mapping
from typing import Any

from . import __version__
from .models import Violation
from .reporting.common import normalize_slashes
from .thresholds import THRESHOLD_METRICS

BASELINE_SCHEMA = "xlizard-baseline/1"
_KEY_FIELDS = ("file", "scope", "name", "metric")


def _path_key(filename: str) -> str:
    normalized = normalize_slashes(filename)
    normalized = posixpath.normpath(normalized)
    if normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _key(filename: str, scope: str, name: str, metric: str) -> tuple[str, str, str, str]:
    return (_path_key(filename), scope, name, metric)


def _violation_key(violation: Violation) -> tuple[str, str, str, str]:
    return _key(violation.filename, violation.scope, violation.name, violation.metric)


def build_baseline(violations: Iterable[Violation]) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for violation in violations:
        entries.append({
            "file": _path_key(violation.filename),
            "scope": violation.scope,
            "name": violation.name,
            "metric": violation.metric,
            "value": violation.value,
            "threshold": violation.threshold,
        })
    entries.sort(key=lambda e: (e["file"], e["scope"], e["name"], e["metric"], float(e["value"])))
    return {
        "schema": BASELINE_SCHEMA,
        "tool": "xLizard",
        "version": __version__,
        "violations": entries,
    }


def render_baseline(violations: Iterable[Violation]) -> str:
    return json.dumps(build_baseline(violations), ensure_ascii=True, indent=2) + "\n"


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"baseline: {field} must be a number")
    if not math.isfinite(float(value)) or float(value) < 0:
        raise ValueError(f"baseline: {field} must be finite and non-negative")
    return float(value)


def parse_baseline(text: str) -> list[dict[str, Any]]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"baseline: invalid JSON: {exc.msg} at line {exc.lineno}") from exc
    if not isinstance(document, dict) or document.get("schema") != BASELINE_SCHEMA:
        raise ValueError(f"baseline: expected schema {BASELINE_SCHEMA!r}")
    raw_entries = document.get("violations")
    if not isinstance(raw_entries, list):
        raise ValueError("baseline: 'violations' must be a list")
    entries: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_entries, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"baseline: violation #{index} must be an object")
        for field in ("file", "scope", "name", "metric"):
            if not isinstance(raw.get(field), str):
                raise ValueError(f"baseline: violation #{index} field '{field}' must be a string")
        if raw["scope"] not in ("function", "file"):
            raise ValueError(f"baseline: violation #{index} has invalid scope")
        if raw["metric"] not in THRESHOLD_METRICS:
            raise ValueError(f"baseline: violation #{index} has unknown metric '{raw['metric']}'")
        value = _number(raw.get("value"), f"violations[{index}].value")
        threshold = _number(raw.get("threshold", 0), f"violations[{index}].threshold")
        entries.append({
            "file": _path_key(raw["file"]),
            "scope": raw["scope"],
            "name": raw["name"],
            "metric": raw["metric"],
            "value": value,
            "threshold": threshold,
        })
    return entries


def filter_baselined(violations: Iterable[Violation],
                     baseline: list[Mapping[str, Any]]) -> tuple[list[Violation], int]:
    """Suppress known violations whose value did not worsen.

    Matching ignores line numbers; duplicates of the same file/scope/name/metric
    are matched as a multiset. A current value greater than every remaining
    baseline value is reported as new debt.
    """
    known: dict[tuple[str, str, str, str], list[float]] = {}
    for entry in baseline:
        key = _key(str(entry["file"]), str(entry["scope"]), str(entry["name"]), str(entry["metric"]))
        known.setdefault(key, []).append(float(entry["value"]))
    for values in known.values():
        values.sort()
    remaining: list[Violation] = []
    suppressed = 0
    for violation in violations:
        values = known.get(_violation_key(violation))
        matched = None
        if values:
            for index, accepted in enumerate(values):
                if float(violation.value) <= accepted:
                    matched = index
                    break
        if matched is None:
            remaining.append(violation)
        else:
            values.pop(matched)
            suppressed += 1
    return remaining, suppressed


__all__ = [
    "BASELINE_SCHEMA", "build_baseline", "filter_baselined",
    "parse_baseline", "render_baseline",
]
