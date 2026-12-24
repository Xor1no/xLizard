"""High-level analysis entry points used by the CLI and library callers."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .analyzer import analyze_file, analyze_source
from .discovery import discover_files
from .models import FileInfo, FunctionInfo


@dataclass(slots=True)
class AnalysisRun:
    files: list[FileInfo] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _analyze_safe(path: str, max_file_size: int,
                  language: str | None = None) -> tuple[FileInfo | None, str | None]:
    try:
        return analyze_file(path, max_file_size=max_file_size, language=language), None
    except ValueError as exc:
        return None, f"{path}: {exc}"
    except OSError as exc:
        return None, f"{path}: {exc}"
    except Exception as exc:  # malformed input must not abort the whole run
        return None, f"{path}: analysis failed ({type(exc).__name__}: {exc})"


def analyze_paths(paths, *, exclude_patterns=None, languages=None, threads: int = 1,
                  max_file_size: int = 10 * 1024 * 1024, excluded_dirs=None) -> AnalysisRun:
    """Discover, analyze and return files in deterministic input order."""
    discovery = discover_files(paths, exclude_patterns=exclude_patterns,
                               languages=languages, excluded_dirs=excluded_dirs)
    run = AnalysisRun(warnings=list(discovery.warnings))
    files = discovery.files
    workers = os.cpu_count() or 1 if threads == 0 else threads
    if workers < 1:
        raise ValueError("threads must be zero (all cores) or a positive integer")
    if not files:
        return run
    if workers == 1 or len(files) == 1:
        results = [_analyze_safe(path, max_file_size, discovery.languages.get(path)) for path in files]
    else:
        with ThreadPoolExecutor(max_workers=min(workers, len(files))) as pool:
            results = list(pool.map(
                lambda p: _analyze_safe(p, max_file_size, discovery.languages.get(p)), files))
    for info, warning in results:
        if info is not None:
            run.files.append(info)
        if warning is not None:
            run.warnings.append(warning)
    return run


__all__ = ["AnalysisRun", "analyze_paths", "analyze_file", "analyze_source", "FileInfo", "FunctionInfo"]
