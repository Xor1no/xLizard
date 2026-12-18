import contextlib
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from xlizard.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        self.c = self.src / "busy.c"
        self.c.write_text(
            "int busy(int a, int b) {\n    if (a && b) return 1;\n    return 0;\n}\n"
            "int quiet(void) { return 0; }\n",
            encoding="utf-8",
        )
        self.cpp = self.root / "lib"
        self.cpp.mkdir()
        (self.cpp / "widget.cpp").write_text(
            "namespace ui { struct W { int get() const { return 1; } }; }\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_default_text_report_and_exit_codes(self):
        code, out, err = self.run_cli(self.root)
        self.assertEqual(code, 0)
        self.assertIn("busy", out)
        self.assertIn("ui::W::get", out)
        self.assertIn("Warnings: 0", out)
        self.assertEqual(err, "")
        code, out, err = self.run_cli("-C", "1", "-a", "1", "-i", "0", self.root)
        self.assertEqual(code, 1)
        self.assertIn("cyclomatic_complexity", out)
        self.assertIn("parameter_count", out)
        code, _, _ = self.run_cli("-C", "1", "-a", "1", "-i", "2", self.root)
        self.assertEqual(code, 0)
        code, _, _ = self.run_cli("-C", "1", "-a", "1", "-i", "-1", self.root)
        self.assertEqual(code, 0)

    def test_threshold_overrides_are_not_lost(self):
        out_file = self.root / "report.html"
        code, _, _ = self.run_cli(
            "-C", "30", "-L", "50", "-a", "7", "-T", "nloc=9",
            "-T", "cyclomatic_complexity=4", "--html", "-o", out_file, self.root,
        )
        self.assertEqual(code, 0)
        html = out_file.read_text(encoding="utf-8")
        data = json.loads(re.search(r"const XLIZARD_DATA = (\{.*?\});", html, re.S).group(1))
        thresholds = data["dashboard"]["thresholds"]
        self.assertEqual(thresholds["cyclomatic_complexity"], 4)
        self.assertEqual(thresholds["parameter_count"], 7)
        self.assertEqual(thresholds["length"], 50)
        self.assertEqual(thresholds["nloc"], 9)
        self.assertEqual(thresholds["token_count"], 500)

    def test_html_thresholds_respected_in_summary_and_exit(self):
        out_file = self.root / "tight.html"
        code, _, _ = self.run_cli("-T", "cyclomatic_complexity=1", "-i", "0",
                                  "--html", "-o", out_file, self.root)
        self.assertEqual(code, 1)
        html = out_file.read_text(encoding="utf-8")
        data = json.loads(re.search(r"const XLIZARD_DATA = (\{.*?\});", html, re.S).group(1))
        self.assertEqual(data["dashboard"]["thresholds"]["cyclomatic_complexity"], 1)
        self.assertGreater(data["problem_files"], 0)

    def test_workers_zero_and_two_and_negative(self):
        for value in ("0", "2"):
            code, out, _ = self.run_cli("-t", value, "-w", self.root)
            self.assertEqual(code, 0)
            self.assertEqual(out, "")
        code, out, _ = self.run_cli("-t", "2", self.root)
        self.assertEqual(code, 0)
        self.assertIn("busy", out)
        code, _, err = self.run_cli("-t", "-1", self.root)
        self.assertEqual(code, 2)
        self.assertIn("error", err)

    def test_warning_only_formats(self):
        code, out, _ = self.run_cli("-C", "1", "-a", "1", "-w", self.root)
        self.assertEqual(code, 1)
        self.assertIn("busy.c:1: warning: busy", out)
        self.assertNotIn("quiet", out)
        code, out, _ = self.run_cli("-C", "1", "-a", "1", "--warning-msvs", self.root)
        self.assertEqual(code, 1)
        self.assertIn("busy.c(1): warning: busy", out)

    def test_output_inferred_from_extension_and_explicit_flag(self):
        html = self.root / "auto.html"
        code, out, _ = self.run_cli("-o", html, self.root)
        self.assertEqual((code, out), (0, ""))
        self.assertIn("<!DOCTYPE html>", html.read_text(encoding="utf-8"))
        self.assertEqual(os.listdir(self.root).count("auto.html"), 1)
        csv_path = self.root / "auto.csv"
        self.run_cli("-o", csv_path, self.root)
        rows = list(csv.reader(io.StringIO(csv_path.read_text(encoding="utf-8"))))
        self.assertEqual(rows[0][0], "file")
        self.assertGreaterEqual(len(rows), 3)
        xml_path = self.root / "auto.xml"
        self.run_cli("-o", xml_path, self.root)
        self.assertEqual(ET.parse(xml_path).getroot().tag, "xlizard_metrics")
        check_path = self.root / "auto.checkstyle.xml"
        code, _, _ = self.run_cli("-C", "1", "-o", check_path, self.root)
        self.assertEqual(code, 1)
        root = ET.parse(check_path).getroot()
        self.assertEqual(root.tag, "checkstyle")
        self.assertTrue(root.findall("./file/error"))
        # Explicit format wins over a different extension.
        overridden = self.root / "actually_xml.html"
        self.run_cli("--xml", "-o", overridden, self.root)
        self.assertEqual(ET.parse(overridden).getroot().tag, "xlizard_metrics")

    def test_structured_formats_print_to_stdout_without_output_file(self):
        code, out, _ = self.run_cli("--csv", self.root)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("file,function,"))
        code, out, _ = self.run_cli("--xml", self.root)
        self.assertEqual(code, 0)
        self.assertEqual(ET.fromstring(out.split("\n", 1)[1]).tag, "xlizard_metrics")
        code, out, _ = self.run_cli("--html", self.root)
        self.assertEqual(code, 0)
        self.assertIn("<!DOCTYPE html>", out)
        code, out, _ = self.run_cli("--checkstyle", self.root)
        self.assertEqual(code, 0)
        self.assertEqual(ET.fromstring(out.split("\n", 1)[1]).tag, "checkstyle")

    def test_single_file_html_is_not_empty_and_works(self):
        out = self.root / "single.html"
        code, _, _ = self.run_cli("--html", "-o", out, self.c)
        self.assertEqual(code, 0)
        html = out.read_text(encoding="utf-8")
        self.assertIn("busy", html)
        self.assertGreater(len(html), 10000)

    def test_excludes_languages_and_input_file(self):
        out = self.root / "excluded.csv"
        self.run_cli("-x", "*.cpp", "-o", out, self.root)
        text = out.read_text(encoding="utf-8")
        self.assertIn("busy.c", text)
        self.assertNotIn("widget.cpp", text)
        out2 = self.root / "onlycpp.csv"
        self.run_cli("-l", "cpp", "-o", out2, self.root)
        text2 = out2.read_text(encoding="utf-8")
        self.assertNotIn("busy.c", text2)
        self.assertIn("widget.cpp", text2)
        listing = self.root / "files.txt"
        listing.write_text(f"\n{self.c}\n\n", encoding="utf-8")
        out3 = self.root / "listed.csv"
        self.run_cli("-f", listing, "-o", out3)
        self.assertIn("busy.c", out3.read_text(encoding="utf-8"))
        self.assertNotIn("widget.cpp", out3.read_text(encoding="utf-8"))

    def test_whitelist_suppresses_function_violations(self):
        white = self.root / "white.txt"
        white.write_text(f"{self.c}:busy\n", encoding="utf-8")
        code, out, _ = self.run_cli("-C", "1", "-a", "1", "-W", white, self.root)
        # busy is whitelisted: only possible remaining file-level violations are checked;
        # the default file thresholds are not exceeded for this fixture.
        self.assertEqual(code, 0)
        self.assertIn("Warnings: 0", out)

    def test_missing_paths_and_bad_arguments_return_two(self):
        code, out, err = self.run_cli(self.root / "does-not-exist")
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)
        self.assertEqual(out, "")
        with self.assertRaises(SystemExit) as caught:
            self.run_cli("-T", "not_a_metric=1", self.root)
        self.assertEqual(caught.exception.code, 2)
        with self.assertRaises(SystemExit) as caught:
            self.run_cli("-T", "nloc=abc", self.root)
        self.assertEqual(caught.exception.code, 2)
        with self.assertRaises(SystemExit) as caught:
            self.run_cli("--html", "--csv", self.root)
        self.assertEqual(caught.exception.code, 2)

    def test_version_and_python_m_entry_point(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            main(["--version"])
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), "xlizard 2.1.1")
        result = subprocess.run(
            [sys.executable, "-m", "xlizard", "--version"],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("xlizard 2.1.1", result.stdout)

    def test_oversized_file_warning_and_no_crash(self):
        code, _, err = self.run_cli("--max-file-size", "5", self.root)
        self.assertEqual(code, 0)
        self.assertIn("maximum size", err)
        self.assertIn("xlizard: warning:", err)


if __name__ == "__main__":
    unittest.main()
