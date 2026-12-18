"""Checkstyle XML containing only actual threshold violations."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..models import Violation
from .xml_report import xml_text


def render_checkstyle(violations: list[Violation]) -> str:
    root = ET.Element("checkstyle", {"version": "10.12.0"})
    by_file: dict[str, list[Violation]] = {}
    for violation in violations:
        by_file.setdefault(violation.filename, []).append(violation)
    for filename, items in by_file.items():
        file_element = ET.SubElement(root, "file", {"name": xml_text(filename)})
        for violation in items:
            message = (
                f"{violation.name}: {violation.metric} "
                f"{violation.value:g} exceeds threshold {violation.threshold:g}"
            )
            ET.SubElement(file_element, "error", {
                "line": str(violation.line or 1),
                "column": "1",
                "severity": "warning",
                "message": xml_text(message),
                "source": f"xlizard.{violation.metric}",
            })
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
