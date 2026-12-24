"""Self-contained, CSP-protected HTML report for C/C++ analysis."""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from .. import __version__
from ..models import FileInfo, FunctionInfo, Violation
from ..thresholds import (
    DEFAULT_THRESHOLDS, FILE_THRESHOLD_METRICS, FUNCTION_THRESHOLD_METRICS,
    check_thresholds,
)
from .common import basename, dirname, html_escape, json_for_script, normalize_slashes

_ASSET_DIR = Path(__file__).resolve().parent.parent / "assets"
_PLACEHOLDER = re.compile(r"@@([A-Z_]+)@@")


@lru_cache(maxsize=1)
def _assets() -> dict[str, str]:
    names = {
        "REPORT_CSS": "report.css",
        "REPORT_JS": "report.js",
        "SHELL": "report-shell.html",
    }
    return {key: (_ASSET_DIR / filename).read_text(encoding="utf-8") for key, filename in names.items()}


def _esc(value: object) -> str:
    return html_escape(value)


def _severity(value: float, limit: float, safe_factor: float = 0.5) -> str:
    if value > limit:
        return "danger"
    if value <= limit * safe_factor:
        return "safe"
    return "warning"


def _badge(value: object, label: str, limit: float | None = None,
           safe_factor: float = 0.5, *, info: bool = False, note: str = "") -> str:
    if info or limit is None:
        css = "info"
        tooltip = note
    else:
        css = _severity(float(value), float(limit), safe_factor)
        safe_line = round(float(limit) * safe_factor, 1)
        tooltip = (f"Threshold: \u2264{safe_line} safe, \u2264{limit} warning, "
                   f">{limit} danger")
        if note:
            tooltip += " " + note
    tip = (f'<div class="tooltip-icon" data-tooltip="{_esc(tooltip)}">?</div>' if tooltip else "")
    return (f'<div class="glass-badge {css}"><span class="badge-value">{_esc(value)}</span>'
            f'<span class="badge-label">{_esc(label)}</span>{tip}</div>')


def _metric_class(value: float, limit: float, disabled: bool = False) -> str:
    if disabled:
        return "metric-value-warning"
    return "metric-value-high" if value > limit else "metric-value-low"


def _table(headers: list[str], rows: list[str], empty: str = "No data") -> str:
    if not rows:
        return f'<div class="status-note" style="padding:1rem 1.5rem">{_esc(empty)}</div>'
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    return (f'<div style="overflow-x:auto"><table class="file-table"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _file_card(info: FileInfo, thresholds: dict[str, int], file_index: int) -> str:
    display = normalize_slashes(info.filename)
    name = basename(display)
    search_tokens = display
    badges = [
        _badge(info.max_cyclomatic_complexity, "Max CC", thresholds["cyclomatic_complexity"]),
        _badge(info.max_cognitive_complexity, "Max Cognitive*", thresholds["cognitive_complexity"], 0.7,
               note="Heuristic: control flow plus curly-brace nesting and grouped logical operators."),
        _badge(info.active_function_count, "Active Funcs", thresholds["function_count"]),
        _badge(info.disabled_function_count, "DSB Func"),
        _badge(info.max_block_depth, "Max Depth", thresholds["max_block_depth"], 0.7),
        _badge(info.pointer_operations, "Ptr Ops*", thresholds["pointer_operations"],
               note="Heuristic estimate: ambiguous typedefs or references may be approximated."),
        _badge(info.preprocessor_directives, "PP Directives", thresholds["preprocessor_directives"]),
        _badge(info.logical_operators, "Logical*", thresholds["logical_operators"],
               note="Heuristic estimate: rvalue references are excluded by context."),
        _badge(info.conditional_statements, "Branches", thresholds["conditional_statements"]),
        _badge(f"{info.comment_percentage:.1f}%", "Comments", info=True),
    ]
    diagnostics = ""
    if info.diagnostics:
        items = "".join(f"<li>{_esc(message)}</li>" for message in info.diagnostics)
        diagnostics = f'<div class="file-diagnostics"><strong>Parser diagnostics</strong><ul>{items}</ul></div>'
    return (
        f'<article class="file-card" data-file-index="{file_index}" data-search="{_esc(search_tokens)}">'
        f'<button class="file-header" type="button" aria-expanded="false">'
        f'<div class="file-title"><span class="file-icon" aria-hidden="true">▰</span>'
        f'<h4 class="file-name">{_esc(name)}</h4></div>'
        f'<div class="file-metrics">{"".join(badges)}</div>'
        f'</button>'
        f'<div class="file-content">{diagnostics}<div class="file-table-host" data-table-host></div>'
        f'<noscript>Enable JavaScript to expand function tables.</noscript></div>'
        f'</article>'
    )


def _files_html(files: list[FileInfo], thresholds: dict[str, int]) -> str:
    groups: dict[str, list[tuple[int, FileInfo]]] = {}
    for index, info in enumerate(files):
        groups.setdefault(dirname(info.filename), []).append((index, info))
    parts: list[str] = []
    for directory in sorted(groups, key=str.casefold):
        items = groups[directory]
        cards = "".join(_file_card(info, thresholds, index) for index, info in items)
        parts.append(
            f'<div class="directory-group">'
            f'<div class="directory-header"><h3 class="directory-name">{_esc(directory)}</h3>'
            f'<div class="directory-count">{len(items)} files</div></div>{cards}</div>'
        )
    if not parts:
        parts.append('<div class="glass-card"><div class="status-note" style="padding:1.5rem">No C or C++ files were analyzed.</div></div>')
    return f'<div class="glass-card"><div class="card-header"><h2 class="card-title">Project Files</h2><div class="directory-count">{len(files)} files</div></div>{"".join(parts)}</div>'


def build_dashboard_data(files: list[FileInfo], thresholds: dict[str, int],
                         violations: list[Violation]) -> dict:
    active = [fn for info in files for fn in info.active_functions]
    total = len(active)
    complexity_values = [fn.ccn for fn in active]
    avg_complexity = sum(complexity_values) / total if total else 0.0
    avg_comments = sum(info.comment_percentage for info in files) / len(files) if files else 0.0
    avg_depth = sum(info.max_block_depth for info in files) / len(files) if files else 0.0
    avg_pointers = sum(info.pointer_operations for info in files) / len(files) if files else 0.0
    avg_directives = sum(info.preprocessor_directives for info in files) / len(files) if files else 0.0
    avg_logical = sum(info.logical_operators for info in files) / len(files) if files else 0.0
    avg_conditional = sum(info.conditional_statements for info in files) / len(files) if files else 0.0
    ccn_limit = thresholds["cyclomatic_complexity"]
    distribution = {
        "low": sum(1 for value in complexity_values if value <= ccn_limit * 0.5),
        "medium": sum(1 for value in complexity_values if ccn_limit * 0.5 < value <= ccn_limit),
        "high": sum(1 for value in complexity_values if value > ccn_limit),
    }
    buckets = {"0-10": 0, "10-20": 0, "20-30": 0, "30-40": 0, "40-50": 0, "50+": 0}
    for info in files:
        value = info.comment_percentage
        if value <= 10:
            buckets["0-10"] += 1
        elif value <= 20:
            buckets["10-20"] += 1
        elif value <= 30:
            buckets["20-30"] += 1
        elif value <= 40:
            buckets["30-40"] += 1
        elif value <= 50:
            buckets["40-50"] += 1
        else:
            buckets["50+"] += 1
    code_ratio = {
        "code": sum(info.lines_of_code for info in files),
        "comments": sum(info.pure_comment_lines for info in files),
        "empty": sum(info.blank_lines for info in files),
    }
    problem_files = len({v.filename for v in violations})
    files_index = [
        {
            "index": index,
            "path": normalize_slashes(info.filename),
            "name": basename(info.filename),
            "functions": [
                {
                    "name": fn.name,
                    "long_name": fn.long_name,
                    "ccn": fn.ccn,
                    "cognitive": fn.cognitive_complexity,
                    "nloc": fn.nloc,
                    "tokens": fn.token_count,
                    "params": fn.parameter_count,
                    "depth": fn.max_block_depth,
                    "disabled": fn.disabled,
                }
                for fn in info.functions
            ],
        }
        for index, info in enumerate(files)
    ]
    return {
        "total_files": len(files),
        "total_functions": total,
        "total_disabled_functions": sum(info.disabled_function_count for info in files),
        "problem_files": problem_files,
        "avg_complexity": round(avg_complexity, 2),
        "avg_comments": round(avg_comments, 2),
        "avg_depth": round(avg_depth, 2),
        "files": files_index,
        "dashboard": {
            "complexity_distribution": distribution,
            "avg_metrics": {
                "complexity": round(avg_complexity, 2),
                "comments": round(avg_comments, 2),
                "depth": round(avg_depth, 2),
                "pointers": round(avg_pointers, 2),
                "directives": round(avg_directives, 2),
                "logical_ops": round(avg_logical, 2),
                "conditionals": round(avg_conditional, 2),
            },
            "comment_ranges": buckets,
            "depth_pointers_data": [
                {"file": normalize_slashes(info.filename), "x": info.pointer_operations,
                 "y": info.max_block_depth}
                for info in files
            ],
            "complexity_nloc_data": [
                {"x": fn.nloc, "y": fn.ccn, "function": fn.name,
                 "file": basename(info.filename)}
                for info in files for fn in info.active_functions
            ],
            "code_ratio": code_ratio,
            "thresholds": dict(thresholds),
        },
    }


def build_directory_stats(files: list[FileInfo], violations: list[Violation]) -> list[dict]:
    """Directory rows for Advanced: CCN is averaged per active function, other fields per file."""
    groups: dict[str, list[FileInfo]] = {}
    for info in files:
        groups.setdefault(dirname(info.filename), []).append(info)
    result: list[dict] = []
    for directory in sorted(groups, key=str.casefold):
        infos = groups[directory]
        functions = [fn for info in infos for fn in info.active_functions]
        names = {info.filename for info in infos}
        problem_functions = len({
            (v.filename, v.name, v.line) for v in violations
            if v.scope == "function" and v.filename in names
        })
        count = len(infos)
        result.append({
            "name": directory,
            "file_count": count,
            "function_count": len(functions),
            "avg_complexity": sum(fn.ccn for fn in functions) / len(functions) if functions else 0.0,
            "max_complexity": max((fn.ccn for fn in functions), default=0),
            "problem_functions": problem_functions,
            "avg_comments": sum(i.comment_percentage for i in infos) / count,
            "avg_depth": sum(i.max_block_depth for i in infos) / count,
            "avg_pointers": sum(i.pointer_operations for i in infos) / count,
            "avg_directives": sum(i.preprocessor_directives for i in infos) / count,
            "avg_logical": sum(i.logical_operators for i in infos) / count,
            "avg_conditional": sum(i.conditional_statements for i in infos) / count,
        })
    return result


def _advanced_html(files: list[FileInfo], thresholds: dict[str, int],
                   violations: list[Violation]) -> str:
    active_rows = []
    for info in files:
        for fn in info.active_functions:
            active_rows.append((fn.ccn, fn.nloc, info, fn))
    active_rows.sort(key=lambda item: (-item[0], item[2].filename, item[3].start_line))
    top_rows = []
    for rank, (ccn, nloc, info, fn) in enumerate(active_rows[:10], 1):
        css = _metric_class(ccn, thresholds["cyclomatic_complexity"])
        top_rows.append(
            f"<tr><td>{rank}</td><td class=\"function-name\">{_esc(fn.name)}</td>"
            f"<td>{_esc(normalize_slashes(info.filename))}:{fn.start_line}</td>"
            f"<td class=\"{css}\">{ccn}</td><td>{nloc}</td><td>{fn.parameter_count}</td>"
            f"<td>{fn.max_block_depth}</td></tr>"
        )
    top_html = _table(
        ["#", "Function", "Location", "CCN", "NLOC", "Params", "Depth"],
        top_rows, "No active functions found",
    )

    directory_rows = []
    for stat in build_directory_stats(files, violations):
        directory_rows.append(
            f"<tr><td>{_esc(stat['name'])}</td><td>{stat['file_count']}</td>"
            f"<td>{stat['function_count']}</td><td>{stat['avg_complexity']:.1f}</td>"
            f"<td>{stat['max_complexity']}</td><td>{stat['problem_functions']}</td>"
            f"<td>{stat['avg_comments']:.1f}%</td><td>{stat['avg_depth']:.1f}</td>"
            f"<td>{stat['avg_pointers']:.1f}</td><td>{stat['avg_directives']:.1f}</td>"
            f"<td>{stat['avg_logical']:.1f}</td><td>{stat['avg_conditional']:.1f}</td></tr>"
        )
    directory_html = _table(
        ["Directory", "Files", "Functions", "Avg CCN", "Max CCN", "Problem functions",
         "Avg comments", "Avg depth", "Avg ptr ops", "Avg directives", "Avg logical", "Avg branches"],
        directory_rows, "No directories",
    )

    ranked = sorted(files, key=lambda info: (info.comment_percentage, info.filename))
    least = ranked[:5]

    def comment_rows(infos: list[FileInfo]) -> list[str]:
        return [
            f"<tr><td>{_esc(normalize_slashes(info.filename))}</td>"
            f"<td>{info.comment_percentage:.2f}%</td><td>{info.comment_lines}</td>"
            f"<td>{info.lines_of_code}</td><td>{info.blank_lines}</td></tr>"
            for info in infos
        ]
    least_html = _table(["File", "Comments %", "Comment lines", "Code lines", "Blank"], comment_rows(least))
    most_html = _table(["File", "Comments %", "Comment lines", "Code lines", "Blank"],
                       comment_rows(list(reversed(ranked[-5:]))))

    def card(title: str, content: str) -> str:
        return f'<div class="glass-card"><div class="card-header"><h2 class="card-title">{_esc(title)}</h2></div>{content}</div>'

    return (
        card("Top Complex Functions", top_html)
        + card("Directory Metrics", directory_html)
        + card("Least Commented Files", least_html)
        + card("Most Commented Files", most_html)
    )


def render_html(files: list[FileInfo], thresholds: dict[str, int] | None = None, *,
                generated: str | None = None, title: str = "xLizard Code Quality Report",
                violations: list[Violation] | None = None,
                duration_seconds: float | None = None,
                baseline_suppressed: int | None = None,
                whitelist_suppressed: int = 0) -> str:
    """Return a complete standalone HTML document. All dynamic text is escaped."""
    thresholds = dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
    if generated is None:
        generated = datetime.now().astimezone().isoformat(timespec="seconds")
    if violations is None:
        violations = check_thresholds(files, thresholds)
    dashboard = build_dashboard_data(files, thresholds, violations)
    nonce = secrets.token_urlsafe(18)
    csp = ("default-src 'none'; script-src 'nonce-" + nonce + "'; "
           "style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; "
           "object-src 'none'; frame-src 'none'; media-src 'none'; worker-src 'none'; "
           "base-uri 'none'; form-action 'none'")
    data_js = "const XLIZARD_DATA = " + json_for_script(dashboard) + ";"
    assets = _assets()
    duration_text = f"{duration_seconds:.3f} s" if duration_seconds is not None else "not recorded"
    threshold_order = (
        "cyclomatic_complexity", "cognitive_complexity", "nloc", "token_count",
        "parameter_count", "length", "max_block_depth", "pointer_operations",
        "preprocessor_directives", "logical_operators", "conditional_statements", "function_count",
    )
    threshold_text = " · ".join(f"{name} {thresholds[name]}" for name in threshold_order if name in thresholds)
    report_notes = [f"Parser diagnostics: {sum(len(info.diagnostics) for info in files)}"]
    if whitelist_suppressed:
        report_notes.append(f"Whitelist suppressed: {whitelist_suppressed}")
    if baseline_suppressed is not None:
        report_notes.append(
            f"Baseline suppressed: {baseline_suppressed}; new warnings remaining: {len(violations)}")
    replacements = {
        "CSP": csp,
        "TITLE": _esc(title),
        "REPORT_CSS": assets["REPORT_CSS"],
        "TOTAL_FILES": str(dashboard["total_files"]),
        "TOTAL_LOC": str(sum(info.lines_of_code for info in files)),
        "GENERATED": _esc(generated),
        "DURATION": _esc(duration_text),
        "REPORT_SETTINGS": _esc(f"Thresholds at generation: {threshold_text}"),
        "REPORT_NOTES": _esc(" · ".join(report_notes)),
        "AVG_COMPLEXITY": f'{dashboard["avg_complexity"]:.1f}',
        "AVG_COMMENTS": f'{dashboard["avg_comments"]:.1f}',
        "AVG_DEPTH": f'{dashboard["avg_depth"]:.1f}',
        "TOTAL_FUNCTIONS": str(dashboard["total_functions"]),
        "TOTAL_DISABLED": str(dashboard["total_disabled_functions"]),
        "PROBLEM_FILES": str(dashboard["problem_files"]),
        "FILES_HTML": _files_html(files, thresholds),
        "ADVANCED_HTML": _advanced_html(files, thresholds, violations),
        "VERSION": _esc(__version__),
        "NONCE": nonce,
        "DATA_JS": data_js,
        "REPORT_JS": assets["REPORT_JS"],
    }
    return _PLACEHOLDER.sub(lambda match: replacements.get(match.group(1), match.group(0)), assets["SHELL"])
