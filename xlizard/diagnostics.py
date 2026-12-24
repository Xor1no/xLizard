"""Parser diagnostics exposed to CLI, SARIF and other integrations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections.abc import Iterable

from .models import FileInfo

_LINE = re.compile(r"\b(?:at|near) line (\d+)\b")


@dataclass(frozen=True, slots=True)
class Diagnostic:
    filename: str
    line: int
    message: str


def collect_diagnostics(files: Iterable[FileInfo]) -> list[Diagnostic]:
    result: list[Diagnostic] = []
    for info in files:
        for message in info.diagnostics:
            match = _LINE.search(message)
            line = int(match.group(1)) if match else 0
            result.append(Diagnostic(info.filename, line, message))
    return result


__all__ = ["Diagnostic", "collect_diagnostics"]
