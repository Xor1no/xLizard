"""Threshold defaults, violation checks and whitelist handling."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from .models import FileInfo, Violation

DEFAULT_THRESHOLDS: dict[str, int] = {
    "cyclomatic_complexity": 20,
    "cognitive_complexity": 15,
    "nloc": 100,
    "token_count": 500,
    "parameter_count": 3,
    "length": 1000,
    "max_block_depth": 3,
    "pointer_operations": 70,
    "preprocessor_directives": 30,
    "logical_operators": 10,
    "conditional_statements": 8,
    "function_count": 20,
}

FUNCTION_THRESHOLD_METRICS = frozenset({
    "cyclomatic_complexity", "cognitive_complexity", "nloc", "token_count", "parameter_count",
    "length", "max_block_depth",
})
FILE_THRESHOLD_METRICS = frozenset({
    "pointer_operations", "preprocessor_directives", "logical_operators",
    "conditional_statements", "function_count",
})
THRESHOLD_METRICS = FUNCTION_THRESHOLD_METRICS | FILE_THRESHOLD_METRICS


def build_thresholds(*, ccn: int = 20, length: int = 1000, arguments: int = 3,
                     overrides: Mapping[str, int] | None = None) -> dict[str, int]:
    """Build a complete thresholds mapping; explicit overrides always win."""
    thresholds = dict(DEFAULT_THRESHOLDS)
    thresholds["cyclomatic_complexity"] = ccn
    thresholds["length"] = length
    thresholds["parameter_count"] = arguments
    if overrides:
        for name, value in overrides.items():
            if name not in THRESHOLD_METRICS:
                raise ValueError(f"unknown metric: {name}")
            if value < 0:
                raise ValueError(f"threshold for {name} must be non-negative")
            thresholds[name] = value
    return thresholds


def check_thresholds(files: Iterable[FileInfo], thresholds: Mapping[str, int]) -> list[Violation]:
    """Return every violation of function-level and file-level thresholds."""
    function_rules = {k: v for k, v in thresholds.items() if k in FUNCTION_THRESHOLD_METRICS}
    file_rules = {k: v for k, v in thresholds.items() if k in FILE_THRESHOLD_METRICS}
    violations: list[Violation] = []
    for file_info in files:
        for function in file_info.active_functions:
            values = function.metric_values()
            for metric, limit in function_rules.items():
                value = values[metric]
                if value > limit:
                    violations.append(Violation(
                        filename=file_info.filename,
                        scope="function",
                        name=function.name,
                        metric=metric,
                        value=value,
                        threshold=limit,
                        line=function.start_line,
                        message=f"{function.name} has {metric}={value} > {limit}",
                    ))
        file_values = file_info.metric_values()
        for metric, limit in file_rules.items():
            value = file_values[metric]
            if value > limit:
                violations.append(Violation(
                    filename=file_info.filename,
                    scope="file",
                    name=file_info.filename,
                    metric=metric,
                    value=value,
                    threshold=limit,
                    line=0,
                    message=f"file metric {metric}={value} > {limit}",
                ))
    return violations


def sort_violations(violations: Iterable[Violation], fields: Iterable[str] | None = None) -> list[Violation]:
    result = list(violations)
    priority = list(fields or [])
    if priority:
        def key(v: Violation):
            try:
                rank = priority.index(v.metric)
            except ValueError:
                rank = len(priority)
            return (rank, v.filename, v.line, v.name, v.metric)
        result.sort(key=key)
    else:
        result.sort(key=lambda v: v.sort_key)
    return result


def _normalize_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def load_whitelist(path: str | Path) -> list[tuple[str | None, frozenset[str]]]:
    """Read ``file:name,name`` entries. A bare ``name,name`` matches any file."""
    text = Path(path).read_text(encoding="utf-8-sig")
    entries: list[tuple[str | None, frozenset[str]]] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        filename = None
        names = line
        separator = _whitelist_separator(line)
        if separator is not None:
            maybe_file = line[:separator].strip()
            maybe_names = line[separator + 1:]
            if maybe_file:
                filename = _normalize_path(maybe_file)
                names = maybe_names
        entries.append((filename, frozenset(n.strip() for n in names.split(",") if n.strip())))
    return entries


def _whitelist_separator(line: str) -> int | None:
    for index, char in enumerate(line):
        if char != ":":
            continue
        if index == 1 and line[0].isalpha():
            continue  # Windows drive letter
        if index > 0 and line[index - 1] == ":":
            continue
        if index + 1 < len(line) and line[index + 1] == ":":
            continue  # C++ namespace separator
        return index
    return None


def might_be_path(text: str) -> bool:
    """Distinguish ``dir/file.c:func`` from ``ns::func`` names."""
    return "/" in text or "\\" in text or "." in text or ":" in text


def filter_whitelisted(violations: Iterable[Violation],
                       entries: Iterable[tuple[str | None, frozenset[str]]]) -> list[Violation]:
    rules = list(entries)
    if not rules:
        return list(violations)
    kept: list[Violation] = []
    for violation in violations:
        normalized = _normalize_path(violation.filename)
        ignore = False
        for filename, names in rules:
            if filename is not None and _normalize_path(filename) != normalized:
                continue
            if "*" in names:
                ignore = True
                break
            if violation.scope == "function" and violation.name in names:
                ignore = True
                break
        if not ignore:
            kept.append(violation)
    return kept
