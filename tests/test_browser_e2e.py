"""Optional real-browser checks. Enabled by XLIZARD_BROWSER_TESTS=1."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from xlizard.analyzer import analyze_source
from xlizard.reporting.html import render_html
from xlizard.thresholds import build_thresholds


def _make_report_project():
    files = []
    for index in range(12):
        names = [f"mod_{index:02d}_fn_{j}" for j in range(8)]
        if index == 9:
            names[3] = "needle_handler"
        source = "\n".join(f"int {name}(void) {{ return {j}; }}" for j, name in enumerate(names)) + "\n"
        files.append(analyze_source(source, f"group_{index // 6}/mod_{index:02d}.c", language="c"))
    big = "\n".join(f"int big_fn_{j:03d}(void) {{ return {j}; }}" for j in range(450)) + "\n"
    files.append(analyze_source(big, "group_b/big_02.c", language="c"))
    hostile = "int foo<svg/onload=document.body.dataset.xss=1>(int a) { return a; }\n"
    files.append(analyze_source(hostile, "group_x/<img src=x onerror=alert(1)>.c", language="c"))
    report = render_html(files, build_thresholds(), generated="2026-12-18 21:00")
    return report


@unittest.skipUnless(os.environ.get("XLIZARD_BROWSER_TESTS") == "1",
                     "set XLIZARD_BROWSER_TESTS=1 to run headless browser checks")
class BrowserE2ETests(unittest.TestCase):
    def test_report_interactions_in_headless_chrome(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        script = Path(__file__).with_name("browser_e2e.mjs")
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "large_report.html"
            report_path.write_text(_make_report_project(), encoding="utf-8")
            env = os.environ.copy()
            env["XLIZARD_BROWSER_TESTS"] = "1"
            completed = subprocess.run(
                [node, str(script), str(report_path)],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=90, env=env,
            )
        self.assertEqual(completed.returncode, 0,
                         msg=f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}")
        self.assertIn('"ok":true', completed.stdout)


if __name__ == "__main__":
    unittest.main()
