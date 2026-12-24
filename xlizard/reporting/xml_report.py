"""Structured XML report built with ElementTree (no string concatenation)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .. import __version__
from ..models import FileInfo

_INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


def xml_text(value: object) -> str:
    return _INVALID_XML.sub("", str(value))


def _add(parent: ET.Element, name: str, value: object) -> ET.Element:
    element = ET.SubElement(parent, name)
    element.text = xml_text(value)
    return element


def render_xml(files: list[FileInfo], generated: str | None = None) -> str:
    root = ET.Element("xlizard_metrics", {
        "version": __version__,
        "generated": xml_text(generated or ""),
    })
    summary = ET.SubElement(root, "summary")
    summary.set("files", str(len(files)))
    summary.set("functions", str(sum(len(f.functions) for f in files)))
    summary.set("active_functions", str(sum(f.active_function_count for f in files)))
    summary.set("diagnostics", str(sum(len(f.diagnostics) for f in files)))
    files_element = ET.SubElement(root, "files")
    for info in files:
        file_element = ET.SubElement(files_element, "file", {
            "name": xml_text(info.filename.replace("\\", "/").rsplit("/", 1)[-1]),
            "path": xml_text(info.filename),
            "language": info.language,
        })
        active = info.active_functions
        _add(file_element, "max_nloc", max((f.nloc for f in active), default=0))
        _add(file_element, "max_ccn", max((f.ccn for f in active), default=0))
        _add(file_element, "max_cognitive_complexity", info.max_cognitive_complexity)
        _add(file_element, "max_token_count", max((f.token_count for f in active), default=0))
        _add(file_element, "max_parameter_count", max((f.parameter_count for f in active), default=0))
        _add(file_element, "max_func", info.function_count)
        _add(file_element, "max_comment_percentage", info.comment_percentage)
        _add(file_element, "max_block_depth", info.max_block_depth)
        _add(file_element, "max_pointer_operations", info.pointer_operations)
        _add(file_element, "max_preprocessor_directives", info.preprocessor_directives)
        _add(file_element, "total_lines", info.total_lines)
        _add(file_element, "lines_of_code", info.lines_of_code)
        _add(file_element, "comment_lines", info.comment_lines)
        _add(file_element, "pure_comment_lines", info.pure_comment_lines)
        _add(file_element, "blank_lines", info.blank_lines)
        _add(file_element, "logical_operators", info.logical_operators)
        _add(file_element, "conditional_statements", info.conditional_statements)
        _add(file_element, "function_count", info.function_count)
        _add(file_element, "active_function_count", info.active_function_count)
        _add(file_element, "disabled_function_count", info.disabled_function_count)
        diagnostics_element = ET.SubElement(file_element, "diagnostics")
        for message in info.diagnostics:
            _add(diagnostics_element, "diagnostic", message)
        functions_element = ET.SubElement(file_element, "functions")
        for function in info.functions:
            function_element = ET.SubElement(functions_element, "function", {
                "name": xml_text(function.name),
                "start_line": str(function.start_line),
                "end_line": str(function.end_line),
                "disabled": "true" if function.disabled else "false",
            })
            _add(function_element, "nloc", function.nloc)
            _add(function_element, "cyclomatic_complexity", function.ccn)
            _add(function_element, "cognitive_complexity", function.cognitive_complexity)
            _add(function_element, "token_count", function.token_count)
            _add(function_element, "parameter_count", function.parameter_count)
            _add(function_element, "length", function.length)
            _add(function_element, "max_block_depth", function.max_block_depth)
    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode", short_empty_elements=True)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"
