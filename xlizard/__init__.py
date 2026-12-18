"""xLizard 2 — offline static analysis for C and C++ with zero runtime dependencies."""

__version__ = "2.0.3"

from .analyzer import analyze_file, analyze_source
from .api import AnalysisRun, analyze_paths
from .lexer import lex
from .models import FileInfo, FunctionInfo, Violation
from .reporting.html import render_html
from .thresholds import (
    DEFAULT_THRESHOLDS, build_thresholds, check_thresholds, filter_whitelisted,
    load_whitelist,
)

__all__ = [
    "__version__", "AnalysisRun", "FileInfo", "FunctionInfo", "Violation",
    "analyze_file", "analyze_paths", "analyze_source", "lex", "render_html",
    "DEFAULT_THRESHOLDS", "build_thresholds", "check_thresholds",
    "filter_whitelisted", "load_whitelist",
]
