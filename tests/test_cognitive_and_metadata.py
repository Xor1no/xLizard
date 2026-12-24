"""Cognitive complexity, report metadata and header language selection."""

from __future__ import annotations

import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

from xlizard.analyzer import analyze_file, analyze_source
from xlizard.api import analyze_paths
from xlizard.cli import main
from xlizard.reporting.html import render_html
from xlizard.thresholds import build_thresholds, check_thresholds


class CognitiveComplexityTests(unittest.TestCase):
    def test_nesting_else_and_logical_sequences(self):
        nested = (
            "int nested(int a) {\n"
            "    if (a) {\n"
            "        for (;;) {\n"
            "            while (a) { a--; }\n"
            "        }\n"
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        fn = analyze_source(nested, "nested.c").functions[0]
        self.assertEqual((fn.ccn, fn.cognitive_complexity), (4, 6))

        branches = (
            "int branch(int a, int b) {\n"
            "    if (a) { return 1; }\n"
            "    else if (b) { return 2; }\n"
            "    else { return 3; }\n"
            "}\n"
        )
        fn = analyze_source(branches, "branch.c").functions[0]
        self.assertEqual((fn.ccn, fn.cognitive_complexity), (3, 3))

        logical = (
            "int logic(int a, int b, int c) {\n"
            "    if (a && b && c) return 1;\n"
            "    if (a && b || c) return 2;\n"
            "    return 0;\n"
            "}\n"
        )
        fn = analyze_source(logical, "logic.c").functions[0]
        self.assertEqual((fn.ccn, fn.cognitive_complexity), (7, 5))

    def test_rvalue_references_do_not_increase_cognitive_score(self):
        source = (
            "int call() {\n"
            "    auto f = []<typename T>(T&& value) { return value; };\n"
            "    return f(1);\n"
            "}\n"
        )
        fn = analyze_source(source, "lambda.cpp").functions[0]
        self.assertEqual((fn.ccn, fn.cognitive_complexity), (1, 0))

    def test_cognitive_threshold_participates_in_violations_and_sarif_rule(self):
        source = "int branch(int a) { if (a) { return 1; } return 0; }\n"
        info = analyze_source(source, "branch.c")
        violations = check_thresholds([info], build_thresholds(overrides={"cognitive_complexity": 0}))
        cognitive = [v for v in violations if v.metric == "cognitive_complexity"]
        self.assertEqual(len(cognitive), 1)
        self.assertEqual((cognitive[0].value, cognitive[0].threshold), (1, 0))


class ReportMetadataTests(unittest.TestCase):
    def test_html_contains_time_duration_thresholds_and_baseline_counts(self):
        source = "int busy(int a) { if (a) return 1; return 0; }\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "busy.c"
            path.write_text(source, encoding="utf-8")
            baseline = root / "baseline.json"
            html_path = root / "report.html"
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(main(["-C", "1", "--write-baseline", str(baseline), str(path)]), 0)
                self.assertEqual(main(["-C", "1", "--baseline", str(baseline), "--html", "-o", str(html_path), str(path)]), 0)
            html = html_path.read_text(encoding="utf-8")
            self.assertRegex(html, r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}")
            self.assertRegex(html, r"analysis \d+\.\d{3} s")
            self.assertIn("Thresholds at generation: cyclomatic_complexity 1 · cognitive_complexity 15", html)
            self.assertIn("Parser diagnostics: 0", html)
            self.assertIn("Baseline suppressed: 1; new warnings remaining: 0", html)

    def test_render_html_records_whitelist_and_duration_explicitly(self):
        info = analyze_source("int ok(void) { return 0; }\n", "ok.c")
        html = render_html([info], build_thresholds(), generated="2026-12-24T20:00:00+03:00",
                           duration_seconds=0.125, baseline_suppressed=2, whitelist_suppressed=3)
        self.assertIn("analysis 0.125 s", html)
        self.assertIn("Whitelist suppressed: 3", html)
        self.assertIn("Baseline suppressed: 2; new warnings remaining: 0", html)


class HeaderLanguageTests(unittest.TestCase):
    def test_cpp_language_selects_cpp_mode_for_h_headers(self):
        source = "inline int f(int a, int b) { return a and b; }\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = root / "widget.h"
            header.write_text(source, encoding="utf-8")
            cpp = analyze_paths([str(root)], languages=["cpp"]).files[0]
            self.assertEqual((cpp.language, cpp.functions[0].ccn, cpp.logical_operators), ("cpp", 2, 1))
            default = analyze_paths([str(root)]).files[0]
            self.assertEqual((default.language, default.functions[0].ccn, default.logical_operators), ("c", 1, 0))
            explicit = analyze_file(header, language="cpp")
            self.assertEqual((explicit.language, explicit.functions[0].ccn), ("cpp", 2))


if __name__ == "__main__":
    unittest.main()
