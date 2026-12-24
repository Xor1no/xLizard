"""SARIF 2.1.0 output for code scanning and CI annotations."""

from __future__ import annotations

import json
import os

from .. import __version__
from ..diagnostics import Diagnostic, collect_diagnostics
from ..models import FileInfo, Violation
from ..thresholds import DEFAULT_THRESHOLDS
from .common import normalize_slashes

_INFORMATION_URI = "https://github.com/Xor1no/xLizard"

_RULE_TEXT: dict[str, tuple[str, str]] = {
    "cyclomatic_complexity": (
        "Cyclomatic complexity threshold exceeded",
        "CCN is 1 plus decision points in the function body: if, for, while, case, catch, "
        "logical operators, ternary and conditional preprocessor directives inside the body.",
    ),
    "cognitive_complexity": (
        "Cognitive complexity threshold exceeded",
        "Nesting-aware heuristic: control-flow keywords cost 1 plus curly-brace depth, "
        "else/goto/ternary cost 1, and logical operator sequences are grouped.",
    ),
    "nloc": ("Function NLOC threshold exceeded", "Non-comment lines of code from the function declaration to its closing brace."),
    "token_count": ("Function token count threshold exceeded", "Non-trivial tokens in the function declaration and body; a directive counts as one token."),
    "parameter_count": ("Parameter count threshold exceeded", "Number of parameters in the function declaration; (void) and () are zero."),
    "length": ("Function length threshold exceeded", "Physical lines from the function declaration through its closing brace."),
    "max_block_depth": ("Maximum block depth threshold exceeded", "Maximum nesting of curly-brace blocks inside the function body."),
    "pointer_operations": ("Pointer operations threshold exceeded", "Heuristic count of pointer-related operators in the file."),
    "preprocessor_directives": ("Preprocessor directives threshold exceeded", "Number of logical preprocessor directives in the file."),
    "logical_operators": ("Logical operators threshold exceeded", "Heuristic count of logical operators in the file, excluding rvalue references by context."),
    "conditional_statements": ("Conditional statements threshold exceeded", "Number of conditional and loop keywords in the file."),
    "function_count": ("Active function count threshold exceeded", "Number of active function definitions in the file; disabled functions are excluded."),
}
_DIAGNOSTIC_RULE = "xlizard.parser_diagnostic"


def _artifact_uri(filename: str) -> str:
    if not os.path.isabs(filename):
        return normalize_slashes(filename)
    try:
        relative = os.path.relpath(filename, os.getcwd())
    except ValueError:
        relative = ".."
    if relative != ".." and not relative.startswith(".." + os.sep):
        return normalize_slashes(relative)
    try:
        from pathlib import Path
        return Path(filename).as_uri()
    except ValueError:
        return normalize_slashes(filename)


def _rules() -> list[dict[str, object]]:
    rules: list[dict[str, object]] = []
    for metric, (title, description) in _RULE_TEXT.items():
        rules.append({
            "id": f"xlizard.{metric}",
            "name": "".join(word.title() for word in metric.split("_")),
            "shortDescription": {"text": title},
            "fullDescription": {"text": description},
            "defaultConfiguration": {"level": "warning"},
            "helpUri": f"{_INFORMATION_URI}/blob/v{__version__}/README.md",
            "properties": {"metric": metric, "threshold": DEFAULT_THRESHOLDS[metric]},
        })
    rules.append({
        "id": _DIAGNOSTIC_RULE,
        "name": "ParserDiagnostic",
        "shortDescription": {"text": "Source could not be parsed completely"},
        "fullDescription": {"text": "The tolerant C/C++ parser reported an unbalanced delimiter, unterminated literal/comment or unexpected character. Metrics for this file may be incomplete."},
        "defaultConfiguration": {"level": "error"},
        "helpUri": f"{_INFORMATION_URI}/blob/v{__version__}/README.md",
    })
    return rules


def _location(filename: str, line: int, *, name: str = "", scope: str = "") -> dict[str, object]:
    location: dict[str, object] = {
        "physicalLocation": {
            "artifactLocation": {"uri": _artifact_uri(filename)},
            "region": {"startLine": max(1, int(line or 1))},
        }
    }
    if scope == "function" and name:
        location["logicalLocations"] = [{
            "name": name,
            "fullyQualifiedName": name,
            "kind": "function",
        }]
    return location


def render_sarif(files: list[FileInfo], violations: list[Violation],
                 diagnostics: list[Diagnostic] | None = None) -> str:
    """Return a deterministic SARIF 2.1.0 document (without volatile timestamps)."""
    if diagnostics is None:
        diagnostics = collect_diagnostics(files)
    results: list[dict[str, object]] = []
    for violation in violations:
        results.append({
            "ruleId": f"xlizard.{violation.metric}",
            "ruleIndex": list(_RULE_TEXT).index(violation.metric),
            "level": "warning",
            "message": {"text": violation.message or f"{violation.metric}={violation.value} > {violation.threshold}"},
            "locations": [_location(violation.filename, violation.line, name=violation.name, scope=violation.scope)],
            "properties": {
                "metric": violation.metric,
                "value": violation.value,
                "threshold": violation.threshold,
                "scope": violation.scope,
            },
        })
    for diagnostic in diagnostics:
        results.append({
            "ruleId": _DIAGNOSTIC_RULE,
            "ruleIndex": len(_RULE_TEXT),
            "level": "error",
            "message": {"text": diagnostic.message},
            "locations": [_location(diagnostic.filename, diagnostic.line)],
            "properties": {"kind": "parser_diagnostic"},
        })
    document = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "xLizard",
                "version": __version__,
                "semanticVersion": __version__,
                "informationUri": _INFORMATION_URI,
                "rules": _rules(),
            }},
            "columnKind": "utf16CodeUnits",
            "results": results,
        }],
    }
    return json.dumps(document, ensure_ascii=True, indent=2) + "\n"


__all__ = ["render_sarif"]
