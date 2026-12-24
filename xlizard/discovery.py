"""Discovery of C and C++ source files."""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path

LANGUAGE_EXTENSIONS: dict[str, str] = {
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".c++": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".h++": "cpp",
    ".inl": "cpp",
    ".ipp": "cpp",
    ".tpp": "cpp",
}
SUPPORTED_EXTENSIONS = frozenset(LANGUAGE_EXTENSIONS)
DEFAULT_EXCLUDED_DIRS = frozenset({
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules",
    ".tox", ".mypy_cache", ".pytest_cache",
})


class DiscoveryError(Exception):
    pass


@dataclass(slots=True)
class DiscoveryResult:
    files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    languages: dict[str, str] = field(default_factory=dict)


def _normalize_languages(languages: list[str] | tuple[str, ...] | set[str] | None) -> set[str]:
    if not languages:
        return {"c", "cpp"}
    result: set[str] = set()
    for item in languages:
        value = item.strip().lower()
        if value in ("c",):
            result.add("c")
        elif value in ("cpp", "c++", "cxx"):
            result.add("cpp")
        else:
            raise ValueError(f"unsupported language: {item}")
    return result


def _extension_allowed(name: str, languages: set[str]) -> str | None:
    suffix = Path(name).suffix
    lower = suffix.lower()
    if suffix == ".C":
        return "cpp" if "cpp" in languages else None
    lang = LANGUAGE_EXTENSIONS.get(lower)
    if lang is None:
        return None
    if lower == ".h":
        if "c" in languages:
            return "c"
        return "cpp" if "cpp" in languages else None
    return lang if lang in languages else None


def _excluded(path: str, patterns: list[str]) -> bool:
    normalized = path.replace("\\", "/")
    for pattern in patterns:
        candidate = pattern.replace("\\", "/")
        if fnmatch.fnmatchcase(normalized, candidate):
            return True
        if fnmatch.fnmatch(normalized.lower(), candidate.lower()):
            return True
    return False


def discover_files(paths, *, exclude_patterns=None, languages=None,
                   excluded_dirs=None) -> DiscoveryResult:
    """Expand paths deterministically, skipping VCS/cache directories.

    Symlinked directories are never followed. Every physical file is analyzed
    at most once, even when several input paths overlap.
    """
    if paths is None:
        paths = ["."]
    elif isinstance(paths, (str, os.PathLike)):
        paths = [str(paths)]
    else:
        paths = [str(p) for p in paths]
    if not paths:
        return DiscoveryResult()
    patterns = [p for p in (exclude_patterns or []) if p]
    selected = _normalize_languages(languages)
    extra_excluded = set(excluded_dirs or ())
    result = DiscoveryResult()
    seen: set[str] = set()

    def consider(path: str) -> None:
        language = _extension_allowed(path, selected)
        if language is None:
            return
        if _excluded(path, patterns):
            return
        canonical = os.path.normcase(os.path.realpath(path))
        if canonical in seen:
            return
        try:
            if not os.path.isfile(path):
                return
        except OSError as exc:
            result.warnings.append(f"cannot stat {path}: {exc}")
            return
        seen.add(canonical)
        result.files.append(path)
        result.languages[path] = language

    for raw_path in paths:
        if not os.path.exists(raw_path):
            raise DiscoveryError(f"path does not exist: {raw_path}")
        if os.path.isfile(raw_path):
            consider(raw_path)
            continue
        if not os.path.isdir(raw_path):
            raise DiscoveryError(f"not a file or directory: {raw_path}")

        def on_error(error: OSError) -> None:
            result.warnings.append(f"cannot read directory {error.filename}: {error.strerror}")

        for root, dirs, files in os.walk(raw_path, topdown=True, followlinks=False, onerror=on_error):
            kept: list[str] = []
            for directory in sorted(dirs):
                if directory in DEFAULT_EXCLUDED_DIRS or directory in extra_excluded:
                    continue
                full = os.path.join(root, directory)
                if os.path.islink(full):
                    continue
                kept.append(directory)
            dirs[:] = kept
            for filename in sorted(files):
                consider(os.path.join(root, filename))
    return result
