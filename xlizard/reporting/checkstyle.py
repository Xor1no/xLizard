"""Checkstyle XML containing only actual threshold violations."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..diagnostics import Diagnostic
from ..models import Violation
from .xml_report import xml_text


def render_checkstyle(violations: list[Violation],
                      diagnostics: list[Diagnostic] | None = None) -> str:
    root = ET.Element("checkstyle", {"version": "10.12.0"})
    by_file: dict[str, list[Violation | Diagnostic]] = {}
    for violation in violations:
        by_file.setdefault(violation.filename, []).append(violation)
    for diagnostic in diagnostics or ():
        by_file.setdefault(diagnostic.filename, []).append(diagnostic)
    for filename, items in by_file.items():
        file_element = ET.SubElement(root, "file", {"name": xml_text(filename)})
        for item in items:
            if isinstance(item, Diagnostic):
                ET.SubElement(file_element, "error", {
                    "line": str(item.line or 1),
                    "column": "1",
                    "severity": "error",
                    "message": xml_text(item.message),
                    "source": "xlizard.parser_diagnostic",
                })
                continue
            message = (
                f"{item.name}: {item.metric} "
                f"{item.value:g} exceeds threshold {item.threshold:g}"
            )
            ET.SubElement(file_element, "error", {
                "line": str(item.line or 1),
                "column": "1",
                "severity": "warning",
                "message": xml_text(message),
                "source": f"xlizard.{item.metric}",
            })
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
