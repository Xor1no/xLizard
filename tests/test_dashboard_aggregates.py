"""Independent checks for every aggregate shown on the HTML dashboard."""

from __future__ import annotations

import json
import re
import unittest

from xlizard.analyzer import analyze_source
from xlizard.reporting.html import (
    build_dashboard_data, build_directory_stats, render_html,
)
from xlizard.thresholds import build_thresholds, check_thresholds

SOURCES = [
    ("a.c", "\n".join([
        "int one(int x) { return x; }",
        "int branchy(int x) { if (x > 0) return 1; return 0; }",
    ]) + "\n"),
    ("src/b.c", "\n".join([
        "/* header comment */",
        "int f(int a, int b) {",
        "    // sum",
        "    if (a && b) {   // mixed",
        "        return a + b;",
        "    }",
        "    return 0;",
        "}",
    ]) + "\n"),
    ("src/sub/c.cpp", "\n".join([
        "namespace n {",
        "template <typename T>",
        "T choose(T a, T b) { return a > b ? a : b; }",
        "int plain(void) { return 0; }",
        "}",
    ]) + "\n"),
    ("src/d.c", "int d(void) { return 1; }\n"),
]


class AggregateTests(unittest.TestCase):
    def setUp(self):
        self.files = [analyze_source(source, name) for name, source in SOURCES]
        self.thresholds = build_thresholds()

    def test_file_metrics_match_manual_counts(self):
        a, b, c, d = self.files
        self.assertEqual((a.total_lines, a.lines_of_code, a.comment_lines, a.comment_percentage), (2, 2, 0, 0.0))
        self.assertEqual((b.total_lines, b.lines_of_code, b.comment_lines), (8, 6, 3))
        self.assertEqual((b.pure_comment_lines, b.mixed_lines, b.blank_lines), (2, 1, 0))
        self.assertEqual(b.comment_percentage, 33.33)
        self.assertEqual((c.total_lines, c.lines_of_code, c.comment_lines), (5, 5, 0))
        self.assertEqual((d.total_lines, d.lines_of_code), (1, 1))
        self.assertEqual([(f.name, f.ccn, f.parameter_count) for f in a.functions],
                         [("one", 1, 1), ("branchy", 2, 1)])
        self.assertEqual([(f.name, f.ccn, f.parameter_count) for f in b.functions],
                         [("f", 3, 2)])
        self.assertEqual([(f.name, f.ccn, f.parameter_count) for f in c.functions],
                         [("n::choose", 2, 2), ("n::plain", 1, 0)])
        self.assertEqual([(f.name, f.ccn, f.parameter_count) for f in d.functions],
                         [("d", 1, 0)])
        self.assertEqual(b.max_block_depth, 1)
        self.assertEqual((b.logical_operators, b.conditional_statements), (1, 1))

    def test_dashboard_averages_are_manual_values(self):
        violations = check_thresholds(self.files, self.thresholds)
        self.assertEqual(violations, [])
        data = build_dashboard_data(self.files, self.thresholds, violations)
        self.assertEqual(data["total_files"], 4)
        self.assertEqual(data["total_functions"], 6)
        self.assertEqual(data["total_disabled_functions"], 0)
        self.assertEqual(data["problem_files"], 0)
        # Average CCN is weighted by active functions: (1+2+3+2+1)/6 = 10/6.
        self.assertEqual(data["avg_complexity"], 1.67)
        # Comment, depth and operator averages are unweighted means of per-file values.
        self.assertEqual(data["avg_comments"], 8.33)       # (0 + 33.33 + 0 + 0) / 4
        self.assertEqual(data["avg_depth"], 0.25)
        dashboard = data["dashboard"]
        self.assertEqual(dashboard["avg_metrics"], {
            "complexity": 1.67, "comments": 8.33, "depth": 0.25, "pointers": 0.0,
            "directives": 0.0, "logical_ops": 0.25, "conditionals": 0.5,
        })
        self.assertEqual(dashboard["complexity_distribution"],
                         {"low": 6, "medium": 0, "high": 0})
        self.assertEqual(dashboard["comment_ranges"], {
            "0-10": 3, "10-20": 0, "20-30": 0, "30-40": 1, "40-50": 0, "50+": 0,
        })
        self.assertEqual(dashboard["code_ratio"], {"code": 14, "comments": 2, "empty": 0})
        self.assertEqual(sum(dashboard["code_ratio"].values()), 16)
        self.assertEqual(dashboard["thresholds"], self.thresholds)
        self.assertEqual([(p["file"], p["x"], p["y"]) for p in dashboard["depth_pointers_data"]],
                         [("a.c", 0, 0), ("src/b.c", 0, 1), ("src/sub/c.cpp", 0, 0), ("src/d.c", 0, 0)])
        self.assertEqual(len(dashboard["complexity_nloc_data"]), 6)
        self.assertEqual(len(data["files"]), 4)
        self.assertEqual([len(item["functions"]) for item in data["files"]], [2, 1, 2, 1])

    def test_directory_stats_manual_values_and_problem_functions(self):
        clean = build_directory_stats(self.files, [])
        stats = {row["name"]: row for row in clean}
        self.assertEqual(list(stats), [".", "src", "src/sub"])
        self.assertEqual(
            (stats["."]["file_count"], stats["."]["function_count"],
             stats["."]["avg_complexity"], stats["."]["max_complexity"],
             stats["."]["problem_functions"], stats["."]["avg_comments"]),
            (1, 2, 1.5, 2, 0, 0.0),
        )
        self.assertEqual(
            (stats["src"]["file_count"], stats["src"]["function_count"],
             stats["src"]["avg_complexity"], stats["src"]["max_complexity"],
             stats["src"]["problem_functions"]),
            (2, 2, 2.0, 3, 0),
        )
        self.assertAlmostEqual(stats["src"]["avg_comments"], 16.665)
        self.assertEqual(stats["src"]["avg_depth"], 0.5)
        self.assertEqual(stats["src"]["avg_logical"], 0.5)
        self.assertEqual(stats["src"]["avg_conditional"], 0.5)
        self.assertEqual(stats["src"]["avg_pointers"], 0.0)
        self.assertEqual(stats["src"]["avg_directives"], 0.0)
        self.assertEqual(
            (stats["src/sub"]["file_count"], stats["src/sub"]["function_count"],
             stats["src/sub"]["avg_complexity"], stats["src/sub"]["max_complexity"]),
            (1, 2, 1.5, 2),
        )

        tight = build_thresholds(ccn=1)
        violations = check_thresholds(self.files, tight)
        self.assertEqual(len(violations), 3)
        tight_stats = {row["name"]: row for row in build_directory_stats(self.files, violations)}
        self.assertEqual(tight_stats["."]["problem_functions"], 1)       # branchy
        self.assertEqual(tight_stats["src"]["problem_functions"], 1)     # f; d has CCN 1
        self.assertEqual(tight_stats["src/sub"]["problem_functions"], 1)  # choose; plain has CCN 1
        tight_data = build_dashboard_data(self.files, tight, violations)
        self.assertEqual(tight_data["problem_files"], 3)

    def test_rendered_html_uses_manual_values_and_explicit_labels(self):
        violations = check_thresholds(self.files, self.thresholds)
        data = build_dashboard_data(self.files, self.thresholds, violations)
        html = render_html(self.files, self.thresholds, generated="2026-12-18 23:00")
        embedded = json.loads(re.search(r"const XLIZARD_DATA = (\{.*?\});", html, re.S).group(1))
        self.assertEqual(embedded, data)
        self.assertIn("Average Comment %", html)
        self.assertNotIn("Average Comment Lines", html)
        self.assertIn("heuristic-note", html)
        self.assertIn("Ptr Ops*", html)
        self.assertIn("Logical*", html)
        self.assertIn("Heuristic estimate", html)
        self.assertIn("16.7%", html)  # src directory average comment percentage


if __name__ == "__main__":
    unittest.main()
