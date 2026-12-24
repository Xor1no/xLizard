"""Plain-text tables and compiler-style warnings."""

from __future__ import annotations

from ..models import FileInfo, Violation
from .common import terminal_safe


def _display_name(function, verbose: bool) -> str:
    name = function.long_name if verbose else function.name
    return name + (" [disabled]" if function.disabled else "")


def format_text(files: list[FileInfo], violations: list[Violation], *,
                verbose: bool = False) -> str:
    lines: list[str] = []
    header = f"{'NLOC':>6} {'CCN':>5} {'Cog*':>5} {'tokens':>7} {'params':>6} {'length':>6} {'depth':>5}  function"
    lines.append(header)
    lines.append("-" * len(header))
    function_count = 0
    for info in files:
        for function in info.functions:
            function_count += 1
            name = terminal_safe(_display_name(function, verbose))
            lines.append(
                f"{function.nloc:6d} {function.ccn:5d} {function.cognitive_complexity:5d} {function.token_count:7d} "
                f"{function.parameter_count:6d} {function.length:6d} "
                f"{function.max_block_depth:5d}  {name}@"
                f"{function.start_line}-{function.end_line}@{terminal_safe(info.filename)}"
            )
    lines.append("")
    file_header = (
        f"{'NLOC':>6} {'CCN':>5} {'tokens':>7} {'comments':>8} {'depth':>5} "
        f"{'ptrops':>6} {'ppdir':>5} {'funcs':>5}  file"
    )
    lines.append(file_header)
    lines.append("-" * len(file_header))
    for info in files:
        lines.append(
            f"{info.lines_of_code:6d} {info.max_cyclomatic_complexity:5d} {info.token_count:7d} "
            f"{info.comment_percentage:7.2f}% {info.max_block_depth:5d} "
            f"{info.pointer_operations:6d} {info.preprocessor_directives:5d} "
            f"{info.function_count:5d}  {terminal_safe(info.filename)}"
        )
    lines.append("")
    total_functions = sum(info.function_count for info in files)
    active_functions = sum(info.active_function_count for info in files)
    disabled = sum(info.disabled_function_count for info in files)
    lines.append(
        f"{len(files)} file(s), {total_functions} function(s), "
        f"{active_functions} active, {disabled} disabled."
    )
    lines.append(f"Warnings: {len(violations)}")
    for violation in violations:
        lines.append(
            f"  {terminal_safe(violation.filename)}:{violation.line}: "
            f"{violation.metric} = {violation.value:g} > {violation.threshold:g} "
            f"in {terminal_safe(violation.name)}"
        )
    return "\n".join(lines) + "\n"


def format_warnings_clang(violations: list[Violation]) -> str:
    lines = []
    for v in violations:
        line = v.line or 1
        lines.append(
            f"{terminal_safe(v.filename)}:{line}: warning: "
            f"{terminal_safe(v.name)}: {v.metric} {v.value:g} exceeds {v.threshold:g}"
        )
    return "\n".join(lines) + ("\n" if lines else "")


def format_warnings_msvs(violations: list[Violation]) -> str:
    lines = []
    for v in violations:
        line = v.line or 1
        lines.append(
            f"{terminal_safe(v.filename)}({line}): warning: "
            f"{terminal_safe(v.name)}: {v.metric} {v.value:g} exceeds {v.threshold:g}"
        )
    return "\n".join(lines) + ("\n" if lines else "")
