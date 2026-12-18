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
        "DUCK_CSS": "duck.css",
        "REPORT_JS": "report.js",
        "DUCK_JS": "duck.js",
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
           safe_factor: float = 0.5, *, info: bool = False) -> str:
    if info or limit is None:
        css = "info"
        tooltip = ""
    else:
        css = _severity(float(value), float(limit), safe_factor)
        safe_line = round(float(limit) * safe_factor, 1)
        tooltip = (f"Threshold: \u2264{safe_line} safe, \u2264{limit} warning, "
                   f">{limit} danger")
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


def _function_rows(info: FileInfo, thresholds: dict[str, int]) -> list[str]:
    rows = []
    for fn in info.functions:
        row_class = ' class="function-disabled"' if fn.disabled else ""
        ccn_cls = _metric_class(fn.ccn, thresholds["cyclomatic_complexity"], fn.disabled)
        nloc_cls = _metric_class(fn.nloc, thresholds["nloc"], fn.disabled)
        token_cls = _metric_class(fn.token_count, thresholds["token_count"], fn.disabled)
        param_cls = _metric_class(fn.parameter_count, thresholds["parameter_count"], fn.disabled)
        depth_cls = _metric_class(fn.max_block_depth, thresholds["max_block_depth"], fn.disabled)
        status = "Disabled" if fn.disabled else "Analyzed"
        status_cls = "metric-value-warning" if fn.disabled else "metric-value-low"
        rows.append(
            f'<tr{row_class}>'
            f'<td class="function-name" title="{_esc(fn.long_name)}">{_esc(fn.name)}</td>'
            f'<td class="{ccn_cls}">{fn.ccn}</td>'
            f'<td class="{nloc_cls}">{fn.nloc}</td>'
            f'<td class="{token_cls}">{fn.token_count}</td>'
            f'<td class="{param_cls}">{fn.parameter_count}</td>'
            f'<td class="{depth_cls}">{fn.max_block_depth}</td>'
            f'<td class="{status_cls}">{status}</td>'
            f'</tr>'
        )
    return rows


def _file_card(info: FileInfo, thresholds: dict[str, int]) -> str:
    display = normalize_slashes(info.filename)
    name = basename(display)
    search_tokens = " ".join([display] + [f.name for f in info.functions])
    badges = [
        _badge(info.max_cyclomatic_complexity, "Max CC", thresholds["cyclomatic_complexity"]),
        _badge(info.active_function_count, "Active Funcs", thresholds["function_count"]),
        _badge(info.disabled_function_count, "DSB Func"),
        _badge(info.max_block_depth, "Max Depth", thresholds["max_block_depth"], 0.7),
        _badge(info.pointer_operations, "Ptr Ops", thresholds["pointer_operations"]),
        _badge(info.preprocessor_directives, "PP Directives", thresholds["preprocessor_directives"]),
        _badge(info.logical_operators, "Logical", thresholds["logical_operators"]),
        _badge(info.conditional_statements, "Branches", thresholds["conditional_statements"]),
        _badge(f"{info.comment_percentage:.1f}%", "Comments", info=True),
    ]
    diagnostics = ""
    if info.diagnostics:
        items = "".join(f"<li>{_esc(message)}</li>" for message in info.diagnostics)
        diagnostics = f'<div class="file-diagnostics"><strong>Parser diagnostics</strong><ul>{items}</ul></div>'
    rows = _function_rows(info, thresholds)
    table_headers = ["Function", "CCN", "LOC", "Tokens", "Params", "Depth", "Status"]
    functions_html = _table(table_headers, rows, "No functions found")
    return (
        f'<article class="file-card" data-search="{_esc(search_tokens)}">'
        f'<button class="file-header" type="button" aria-expanded="false">'
        f'<div class="file-title"><span class="file-icon" aria-hidden="true">▰</span>'
        f'<h4 class="file-name">{_esc(name)}</h4></div>'
        f'<div class="file-metrics">{"".join(badges)}</div>'
        f'</button>'
        f'<div class="file-content">{diagnostics}{functions_html}</div>'
        f'</article>'
    )


def _files_html(files: list[FileInfo], thresholds: dict[str, int]) -> str:
    groups: dict[str, list[FileInfo]] = {}
    for info in files:
        groups.setdefault(dirname(info.filename), []).append(info)
    parts: list[str] = []
    for directory in sorted(groups, key=str.casefold):
        items = groups[directory]
        cards = "".join(_file_card(info, thresholds) for info in items)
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
    return {
        "total_files": len(files),
        "total_functions": total,
        "total_disabled_functions": sum(info.disabled_function_count for info in files),
        "problem_files": problem_files,
        "avg_complexity": round(avg_complexity, 2),
        "avg_comments": round(avg_comments, 2),
        "avg_depth": round(avg_depth, 2),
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

    groups: dict[str, list[FileInfo]] = {}
    for info in files:
        groups.setdefault(dirname(info.filename), []).append(info)
    directory_rows = []
    for directory in sorted(groups, key=str.casefold):
        infos = groups[directory]
        functions = [fn for info in infos for fn in info.active_functions]
        avg_ccn = sum(fn.ccn for fn in functions) / len(functions) if functions else 0.0
        max_ccn = max((fn.ccn for fn in functions), default=0)
        problem_funcs = len({(v.filename, v.name, v.line) for v in violations
                             if v.scope == "function" and v.filename in {i.filename for i in infos}})
        count = len(infos)
        directory_rows.append(
            f"<tr><td>{_esc(directory)}</td><td>{count}</td><td>{len(functions)}</td>"
            f"<td>{avg_ccn:.1f}</td><td>{max_ccn}</td><td>{problem_funcs}</td>"
            f"<td>{sum(i.comment_percentage for i in infos)/count:.1f}%</td>"
            f"<td>{sum(i.max_block_depth for i in infos)/count:.1f}</td>"
            f"<td>{sum(i.pointer_operations for i in infos)/count:.1f}</td>"
            f"<td>{sum(i.preprocessor_directives for i in infos)/count:.1f}</td>"
            f"<td>{sum(i.logical_operators for i in infos)/count:.1f}</td>"
            f"<td>{sum(i.conditional_statements for i in infos)/count:.1f}</td></tr>"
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
                generated: str | None = None, title: str = "xLizard Code Quality Report") -> str:
    """Return a complete standalone HTML document. All dynamic text is escaped."""
    thresholds = dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
    if generated is None:
        generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    violations = check_thresholds(files, thresholds)
    dashboard = build_dashboard_data(files, thresholds, violations)
    nonce = secrets.token_urlsafe(18)
    csp = ("default-src 'none'; script-src 'nonce-" + nonce + "'; "
           "style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; "
           "object-src 'none'; frame-src 'none'; media-src 'none'; worker-src 'none'; "
           "base-uri 'none'; form-action 'none'")
    data_js = "const XLIZARD_DATA = " + json_for_script(dashboard) + ";"
    assets = _assets()
    replacements = {
        "CSP": csp,
        "TITLE": _esc(title),
        "REPORT_CSS": assets["REPORT_CSS"],
        "DUCK_CSS": assets["DUCK_CSS"],
        "TOTAL_FILES": str(dashboard["total_files"]),
        "TOTAL_LOC": str(sum(info.lines_of_code for info in files)),
        "GENERATED": _esc(generated),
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
        "DUCK_JS": assets["DUCK_JS"],
    }
    return _PLACEHOLDER.sub(lambda match: replacements.get(match.group(1), match.group(0)), assets["SHELL"])
