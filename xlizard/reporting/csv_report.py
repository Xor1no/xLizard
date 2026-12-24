"""CSV output with correct quoting and spreadsheet-formula neutralization."""

from __future__ import annotations

import csv
import io

from ..models import FileInfo

COLUMNS = (
    "file", "function", "signature", "start_line", "end_line", "nloc",
    "cyclomatic_complexity", "cognitive_complexity", "token_count", "parameter_count", "length",
    "max_block_depth", "disabled",
)
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def render_csv(files: list[FileInfo]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for info in files:
        for function in info.functions:
            writer.writerow([csv_cell(value) for value in (
                info.filename, function.name, function.long_name,
                function.start_line, function.end_line, function.nloc,
                function.ccn, function.cognitive_complexity, function.token_count, function.parameter_count,
                function.length, function.max_block_depth,
                "true" if function.disabled else "false",
            )])
    return buffer.getvalue()
