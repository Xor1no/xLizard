"""Deterministic volume tests: hundreds of files and thousands of functions."""

from __future__ import annotations

import csv
import io
import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from xlizard.api import analyze_paths
from xlizard.reporting.csv_report import render_csv
from xlizard.reporting.html import render_html
from xlizard.reporting.xml_report import render_xml
from xlizard.thresholds import build_thresholds

FILE_COUNT = 400
FUNCTIONS_PER_FILE = 20


def make_unit(index: int, functions: int = FUNCTIONS_PER_FILE) -> str:
    lines = []
    for j in range(functions):
        name = f"f_{index:03d}_{j:02d}"
        kind = j % 5
        if kind == 0:
            lines.append(f"int {name}(int x) {{ return x + {j}; }}")
        elif kind == 1:
            lines.append(f"int {name}(int x) {{ if (x > 0) return 1; return 0; }}")
        elif kind == 2:
            lines.append(f"int {name}(int x) {{ return x > 0 ? 1 : 0; }}")
        elif kind == 3:
            lines.append(f"int {name}(int x) {{ for (int k = 0; k < x; ++k) {{ x--; }} return x; }}")
        else:
            lines.append(f"int {name}(int x) {{ if (x > 0 && x < 10) return 1; return 0; }}")
    return "\n".join(lines) + "\n"


class VolumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        for index in range(FILE_COUNT):
            directory = root / f"d{index % 20:02d}"
            directory.mkdir(exist_ok=True)
            suffix = ".c" if index % 2 == 0 else ".cpp"
            (directory / f"unit_{index:03d}{suffix}").write_text(make_unit(index), encoding="utf-8")
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sequential_and_threaded_counts_are_exact_and_deterministic(self):
        one = analyze_paths([str(self.root)], threads=1)
        four = analyze_paths([str(self.root)], threads=4)
        self.assertEqual(one.warnings, [])
        self.assertEqual([f.filename for f in one.files], [f.filename for f in four.files])
        self.assertEqual(len(one.files), FILE_COUNT)
        self.assertEqual(sum(f.function_count for f in one.files), FILE_COUNT * FUNCTIONS_PER_FILE)
        self.assertEqual(len({fn.name for info in one.files for fn in info.functions}),
                         FILE_COUNT * FUNCTIONS_PER_FILE)
        self.assertEqual(sum(f.cyclomatic_complexity for f in one.files), FILE_COUNT * 40)
        self.assertEqual(sum(f.conditional_statements for f in one.files), FILE_COUNT * 12)
        self.assertEqual(sum(f.logical_operators for f in one.files), FILE_COUNT * 4)
        self.assertTrue(all(f.max_block_depth == 1 for f in one.files))
        self.assertTrue(all(f.function_count == FUNCTIONS_PER_FILE for f in one.files))
        self.assertTrue(all(info.diagnostics == () for info in one.files))
        self.assertTrue(all(info.comment_percentage == 0.0 for info in one.files))
        self.assertEqual([fn.name for fn in one.files[0].functions[:3]],
                         ["f_000_00", "f_000_01", "f_000_02"])
        self.assertEqual(sorted(f.language for f in one.files).count("c"), FILE_COUNT // 2)
        self.assertEqual(sorted(f.language for f in one.files).count("cpp"), FILE_COUNT // 2)

    def test_reports_scale_and_keep_full_data(self):
        run = analyze_paths([str(self.root)], threads=4)
        thresholds = build_thresholds(overrides={
            "conditional_statements": 1000, "logical_operators": 1000,
            "function_count": 1000, "token_count": 1000,
        })
        html = render_html(run.files, thresholds, generated="2026-12-18 22:00")
        self.assertEqual(html.count('<article class="file-card"'), FILE_COUNT)
        # Function rows are rendered on demand in the browser, not embedded as DOM.
        files_section = html.split('id="filesTab"', 1)[1].split('id="advancedTab"', 1)[0]
        self.assertNotIn("<tbody", files_section)
        data = json.loads(re.search(r"const XLIZARD_DATA = (\{.*?\});", html, re.S).group(1))
        self.assertEqual(len(data["files"]), FILE_COUNT)
        self.assertEqual(sum(len(item["functions"]) for item in data["files"]),
                         FILE_COUNT * FUNCTIONS_PER_FILE)
        self.assertEqual(data["total_functions"], FILE_COUNT * FUNCTIONS_PER_FILE)
        self.assertLess(len(html), 12 * 1024 * 1024)

        rows = list(csv.reader(io.StringIO(render_csv(run.files))))
        self.assertEqual(len(rows), FILE_COUNT * FUNCTIONS_PER_FILE + 1)
        self.assertEqual(rows[0][1], "function")
        self.assertEqual(rows[-1][1], f"f_{FILE_COUNT - 1:03d}_{FUNCTIONS_PER_FILE - 1:02d}")
        root = ET.fromstring(render_xml(run.files).split("\n", 1)[1])
        self.assertEqual(root.find("summary").get("functions"), str(FILE_COUNT * FUNCTIONS_PER_FILE))
        self.assertEqual(len(root.findall("./files/file")), FILE_COUNT)


if __name__ == "__main__":
    unittest.main()
