"""Command line interface for xLizard."""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from datetime import datetime

from . import __version__
from .api import analyze_paths
from .baseline import filter_baselined, parse_baseline, render_baseline
from .diagnostics import collect_diagnostics
from .discovery import DiscoveryError
from .reporting.checkstyle import render_checkstyle
from .reporting.common import atomic_write_text, terminal_safe
from .reporting.csv_report import render_csv
from .reporting.html import render_html
from .reporting.sarif import render_sarif
from .reporting.text import format_text, format_warnings_clang, format_warnings_msvs
from .reporting.xml_report import render_xml
from .thresholds import (
    DEFAULT_THRESHOLDS, THRESHOLD_METRICS, build_thresholds, check_thresholds,
    filter_whitelisted, load_whitelist, sort_violations,
)

_OVERRIDE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\d+)$")
_FORMATS = ("text", "html", "xml", "csv", "checkstyle", "sarif")


def _override(value: str) -> tuple[str, int]:
    match = _OVERRIDE.match(value.strip())
    if not match:
        raise argparse.ArgumentTypeError("expected NAME=INTEGER, for example nloc=40")
    return match.group(1), int(match.group(2))


def _non_negative(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xlizard",
        description="Static complexity and quality metrics for C and C++ (local, stdlib only).",
    )
    parser.add_argument("paths", nargs="*", default=["."], help="C/C++ files or directories (default: .)")
    parser.add_argument("--version", action="version", version=f"xlizard {__version__}")
    parser.add_argument("-V", "--verbose", action="store_true", help="show function signatures")
    parser.add_argument("-l", "--languages", action="append", choices=("c", "cpp"), default=[],
                        help="restrict analysis to C or C++ (may be repeated)")
    parser.add_argument("-C", "--CCN", type=_non_negative, default=20, metavar="N",
                        help="cyclomatic complexity threshold (default: 20)")
    parser.add_argument("-L", "--length", type=_non_negative, default=1000, metavar="N",
                        help="function length threshold in lines (default: 1000)")
    parser.add_argument("-a", "--arguments", type=_non_negative, default=3, metavar="N",
                        help="parameter count threshold (default: 3)")
    parser.add_argument("-T", "--Threshold", action="append", type=_override, default=[],
                        dest="threshold_overrides", metavar="NAME=N",
                        help="override any threshold, e.g. pointer_operations=50")
    parser.add_argument("-f", "--input_file", help="read paths from a UTF-8 text file, one per line")
    parser.add_argument("-o", "--output_file", help="write the report atomically to this file")
    parser.add_argument("-x", "--exclude", action="append", default=[], metavar="GLOB",
                        help="exclude paths matching a glob (may be repeated)")
    parser.add_argument("-t", "--working_threads", type=int, default=1, metavar="N",
                        help="worker threads; 0 uses all CPU cores (default: 1)")
    parser.add_argument("--max-file-size", type=_non_negative, default=10 * 1024 * 1024, metavar="BYTES",
                        help="skip larger files; 0 disables the limit (default: 10 MiB)")
    parser.add_argument("-s", "--sort", action="append", default=[], metavar="METRIC",
                        help="prioritise warnings for this metric (may be repeated)")
    parser.add_argument("-i", "--ignore_warnings", type=int, default=0, metavar="N",
                        help="allow this many warnings before exit 1; negative never fails (default: 0)")
    parser.add_argument("-W", "--whitelist", metavar="FILE",
                        help="file with FILE:function names (or function names) to ignore")
    parser.add_argument("--baseline", metavar="FILE",
                        help="suppress violations recorded in a baseline without worsening")
    parser.add_argument("--write-baseline", metavar="FILE",
                        help="write current violations to a baseline and exit 0")
    parser.add_argument("--strict", action="store_true",
                        help="exit 2 when the parser reports diagnostics")
    parser.add_argument("--report-title", default="xLizard Code Quality Report",
                        help="title for the HTML report")

    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("-H", "--html", action="store_true", help="HTML report (standalone, offline)")
    formats.add_argument("-X", "--xml", action="store_true", help="extended XML report")
    formats.add_argument("--csv", action="store_true", help="CSV with one row per function")
    formats.add_argument("--checkstyle", action="store_true", help="Checkstyle XML with violations only")
    formats.add_argument("--sarif", action="store_true", help="SARIF 2.1.0 for code scanning")
    warnings = parser.add_mutually_exclusive_group()
    warnings.add_argument("-w", "--warnings_only", action="store_true",
                          help="print only warnings in GCC/Clang format")
    warnings.add_argument("--warning-msvs", action="store_true",
                          help="print only warnings in Visual Studio format")
    return parser


def _select_format(args: argparse.Namespace) -> str:
    if args.html:
        return "html"
    if args.xml:
        return "xml"
    if args.csv:
        return "csv"
    if args.checkstyle:
        return "checkstyle"
    if args.sarif:
        return "sarif"
    if args.output_file:
        lower = args.output_file.lower()
        if lower.endswith(".checkstyle.xml"):
            return "checkstyle"
        if lower.endswith(".sarif") or lower.endswith(".sarif.json"):
            return "sarif"
        if lower.endswith(".html") or lower.endswith(".htm"):
            return "html"
        if lower.endswith(".xml"):
            return "xml"
        if lower.endswith(".csv"):
            return "csv"
    return "text"


def _read_path_file(filename: str) -> list[str]:
    with open(filename, "rb") as handle:
        data = handle.read()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1251")
    return [line.strip() for line in text.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    structured = args.html or args.xml or args.csv or args.checkstyle or args.sarif
    if args.warnings_only and structured:
        parser.error("--warnings_only cannot be combined with a structured report format")
    if args.warning_msvs and structured:
        parser.error("--warning-msvs cannot be combined with a structured report format")
    if args.baseline and args.write_baseline:
        parser.error("--baseline and --write-baseline are mutually exclusive")
    if args.write_baseline and (structured or args.warnings_only or args.warning_msvs or args.output_file):
        parser.error("--write-baseline cannot be combined with report output options")
    overrides: dict[str, int] = {}
    for name, value in args.threshold_overrides:
        if name not in THRESHOLD_METRICS:
            parser.error(f"unknown threshold metric '{name}'; candidates: {', '.join(sorted(THRESHOLD_METRICS))}")
        overrides[name] = value
    for field_name in args.sort:
        if field_name not in THRESHOLD_METRICS:
            parser.error(f"unknown sort metric '{field_name}'")
    try:
        thresholds = build_thresholds(ccn=args.CCN, length=args.length,
                                      arguments=args.arguments, overrides=overrides)
    except ValueError as exc:
        parser.error(str(exc))
    whitelist_entries = []
    if args.whitelist:
        try:
            whitelist_entries = load_whitelist(args.whitelist)
        except (OSError, UnicodeError) as exc:
            print(f"xlizard: error: cannot read whitelist: {exc}", file=sys.stderr)
            return 2
    paths = list(args.paths)
    if args.input_file:
        try:
            paths = _read_path_file(args.input_file)
        except (OSError, UnicodeError) as exc:
            print(f"xlizard: error: cannot read input file: {exc}", file=sys.stderr)
            return 2
    started = time.perf_counter()
    try:
        run = analyze_paths(
            paths,
            exclude_patterns=args.exclude,
            languages=args.languages or None,
            threads=args.working_threads,
            max_file_size=args.max_file_size,
        )
    except (DiscoveryError, ValueError) as exc:
        print(f"xlizard: error: {terminal_safe(exc)}", file=sys.stderr)
        return 2
    duration_seconds = time.perf_counter() - started
    for warning in run.warnings:
        print(f"xlizard: warning: {terminal_safe(warning)}", file=sys.stderr)
    diagnostics = collect_diagnostics(run.files)
    for diagnostic in diagnostics:
        where = f"{diagnostic.filename}:{diagnostic.line}: " if diagnostic.line else f"{diagnostic.filename}: "
        print(f"xlizard: diagnostic: {terminal_safe(where + diagnostic.message)}", file=sys.stderr)
    violations = check_thresholds(run.files, thresholds)
    before_whitelist = len(violations)
    if whitelist_entries:
        violations = filter_whitelisted(violations, whitelist_entries)
    whitelist_suppressed = before_whitelist - len(violations)
    violations = sort_violations(violations, args.sort)
    suppressed = 0
    if args.baseline:
        try:
            with open(args.baseline, "r", encoding="utf-8-sig") as handle:
                baseline_entries = parse_baseline(handle.read())
        except (OSError, UnicodeError, ValueError) as exc:
            print(f"xlizard: error: cannot read baseline: {terminal_safe(exc)}", file=sys.stderr)
            return 2
        violations, suppressed = filter_baselined(violations, baseline_entries)
        print(f"xlizard: baseline: {suppressed} known warning(s) suppressed, {len(violations)} new",
              file=sys.stderr)
    if args.write_baseline:
        try:
            atomic_write_text(args.write_baseline, render_baseline(violations))
        except OSError as exc:
            print(f"xlizard: error: cannot write baseline: {terminal_safe(exc)}", file=sys.stderr)
            return 2
        print(f"xlizard: baseline: saved {len(violations)} warning(s) to {terminal_safe(args.write_baseline)}",
              file=sys.stderr)
        return 2 if args.strict and diagnostics else 0

    fmt = _select_format(args)
    generated_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    if args.warnings_only:
        content = format_warnings_clang(violations)
    elif args.warning_msvs:
        content = format_warnings_msvs(violations)
    elif fmt == "html":
        content = render_html(run.files, thresholds, title=args.report_title,
                              violations=violations, generated=generated_iso,
                              duration_seconds=duration_seconds,
                              baseline_suppressed=suppressed if args.baseline else None,
                              whitelist_suppressed=whitelist_suppressed)
    elif fmt == "xml":
        content = render_xml(run.files, generated=generated_iso)
    elif fmt == "csv":
        content = render_csv(run.files)
    elif fmt == "checkstyle":
        content = render_checkstyle(violations, diagnostics=diagnostics)
    elif fmt == "sarif":
        content = render_sarif(run.files, violations, diagnostics=diagnostics)
    else:
        content = format_text(run.files, violations, verbose=args.verbose)

    if args.output_file and args.output_file != "-":
        try:
            atomic_write_text(args.output_file, content)
        except OSError as exc:
            print(f"xlizard: error: cannot write output file: {terminal_safe(exc)}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(content)
        if content and not content.endswith("\n"):
            sys.stdout.write("\n")
    if args.strict and diagnostics:
        return 2
    if args.ignore_warnings >= 0 and len(violations) > args.ignore_warnings:
        return 1
    return 0


__all__ = ["build_parser", "main"]
