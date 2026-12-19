"""xLizard 2 — offline static analysis for C and C++ with zero runtime dependencies."""

__version__ = "2.2.0"

from .analyzer import analyze_file, analyze_source
from .api import AnalysisRun, analyze_paths
from .baseline import build_baseline, filter_baselined, render_baseline
from .diagnostics import Diagnostic, collect_diagnostics
from .lexer import lex
from .models import FileInfo, FunctionInfo, Violation
from .reporting.html import render_html
from .reporting.sarif import render_sarif
from .thresholds import (
    DEFAULT_THRESHOLDS, build_thresholds, check_thresholds, filter_whitelisted,
    load_whitelist,
)

__all__ = [
    "__version__", "AnalysisRun", "FileInfo", "FunctionInfo", "Violation",
    "analyze_file", "analyze_paths", "analyze_source", "lex", "render_html", "render_sarif",
    "Diagnostic", "collect_diagnostics", "build_baseline", "render_baseline", "filter_baselined",
    "DEFAULT_THRESHOLDS", "build_thresholds", "check_thresholds",
    "filter_whitelisted", "load_whitelist",
]
