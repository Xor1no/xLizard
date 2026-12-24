"""User-facing CI/CD contracts: SARIF, diagnostics, baseline and hook metadata."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from xlizard import __version__
from xlizard.analyzer import analyze_source
from xlizard.baseline import (
    BASELINE_SCHEMA, build_baseline, filter_baselined, parse_baseline, render_baseline,
)
from xlizard.cli import main
from xlizard.diagnostics import collect_diagnostics
from xlizard.models import Violation
from xlizard.reporting.sarif import render_sarif
from xlizard.thresholds import build_thresholds, check_thresholds


def run_cli(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class SarifTests(unittest.TestCase):
    def test_sarif_structure_rules_and_relative_uri(self):
        source = "int busy(int a, int b) { if (a && b) return 1; return 0; }\n"
        info = analyze_source(source, "src/busy.c")
        violations = check_thresholds([info], build_thresholds(ccn=1, arguments=1))
        document = json.loads(render_sarif([info], violations))
        self.assertEqual(document["version"], "2.1.0")
        self.assertEqual(document["$schema"], "https://json.schemastore.org/sarif-2.1.0.json")
        run = document["runs"][0]
        driver = run["tool"]["driver"]
        self.assertEqual((driver["name"], driver["version"], driver["semanticVersion"]),
                         ("xLizard", __version__, __version__))
        rules = driver["rules"]
        self.assertEqual(len(rules), 13)
        self.assertEqual(len(run["results"]), 2)
        by_rule = {result["ruleId"]: result for result in run["results"]}
        ccn = by_rule["xlizard.cyclomatic_complexity"]
        self.assertEqual(rules[ccn["ruleIndex"]]["id"], ccn["ruleId"])
        self.assertEqual(ccn["level"], "warning")
        self.assertEqual(ccn["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "src/busy.c")
        self.assertEqual(ccn["locations"][0]["physicalLocation"]["region"]["startLine"], 1)
        self.assertEqual(ccn["locations"][0]["logicalLocations"][0]["name"], "busy")
        self.assertEqual((ccn["properties"]["metric"], ccn["properties"]["value"],
                          ccn["properties"]["threshold"]), ("cyclomatic_complexity", 3, 1))
        self.assertIn("xlizard.parameter_count", by_rule)
        self.assertEqual(json.loads(render_sarif([info], violations)), document)

    def test_empty_and_absolute_paths_are_valid_sarif(self):
        info = analyze_source("int ok(void) { return 0; }\n", "C:\\project\\ok.c")
        document = json.loads(render_sarif([info], []))
        self.assertEqual(document["runs"][0]["results"], [])
        self.assertEqual(len(document["runs"][0]["tool"]["driver"]["rules"]), 13)
        self.assertEqual(len(info.diagnostics), 0)

    def test_parser_diagnostics_in_sarif_checkstyle_xml_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "broken.c"
            source.write_text("int broken(void) { return 0;\n", encoding="utf-8")
            sarif_path = root / "report.sarif"
            code, _, stderr = run_cli(["--sarif", "-o", str(sarif_path), str(source)])
            self.assertEqual(code, 0)
            self.assertIn("xlizard: diagnostic:", stderr)
            self.assertIn("unbalanced '{'", stderr)
            run = json.loads(sarif_path.read_text(encoding="utf-8"))["runs"][0]
            diagnostic = run["results"][-1]
            self.assertEqual(diagnostic["ruleId"], "xlizard.parser_diagnostic")
            self.assertEqual(diagnostic["level"], "error")
            self.assertEqual(diagnostic["locations"][0]["physicalLocation"]["region"]["startLine"], 1)
            self.assertEqual(run["tool"]["driver"]["rules"][diagnostic["ruleIndex"]]["id"],
                             "xlizard.parser_diagnostic")

            strict_path = root / "strict.sarif"
            code, _, stderr = run_cli(["--strict", "--sarif", "-o", str(strict_path), str(source)])
            self.assertEqual(code, 2)
            self.assertIn("xlizard: diagnostic:", stderr)
            self.assertTrue(strict_path.exists())

            checkstyle_path = root / "report.xml"
            code, _, _ = run_cli(["--checkstyle", "-o", str(checkstyle_path), str(source)])
            self.assertEqual(code, 0)
            errors = ET.parse(checkstyle_path).getroot().findall("./file/error")
            self.assertEqual(len(errors), 1)
            self.assertEqual((errors[0].get("severity"), errors[0].get("source")),
                             ("error", "xlizard.parser_diagnostic"))
            code, _, _ = run_cli(["--strict", "--checkstyle", "-o", str(checkstyle_path), str(source)])
            self.assertEqual(code, 2)

            xml_path = root / "metrics.xml"
            code, _, _ = run_cli(["--xml", "-o", str(xml_path), str(source)])
            self.assertEqual(code, 0)
            root_xml = ET.parse(xml_path).getroot()
            self.assertEqual(root_xml.find("summary").get("diagnostics"), "1")
            self.assertIn("unbalanced '{'",
                          root_xml.findtext("./files/file/diagnostics/diagnostic") or "")

    def test_cli_sarif_format_and_whitelist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "sample.c"
            src.write_text("int busy(int a, int b) { if (a && b) return 1; return 0; }\n", encoding="utf-8")
            white = root / "white.txt"
            white.write_text(f"{src}:busy\n", encoding="utf-8")
            out = root / "auto.sarif.json"
            code, stdout, _ = run_cli(["-C", "1", "-W", str(white), "-o", str(out), str(src)])
            self.assertEqual(code, 0)
            self.assertEqual(stdout, "")
            document = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(document["runs"][0]["results"], [])


class BaselineTests(unittest.TestCase):
    def test_build_parse_and_value_ratchet_multiset(self):
        busy = analyze_source("int busy(int a) { if (a) return 1; return 0; }\n", "src/busy.c")
        violations = check_thresholds([busy], build_thresholds(ccn=1))
        self.assertEqual(len(violations), 1)
        baseline = build_baseline(violations)
        self.assertEqual(baseline["schema"], BASELINE_SCHEMA)
        self.assertEqual(baseline["violations"][0]["value"], 2)
        parsed = parse_baseline(render_baseline(violations))
        self.assertEqual(len(parsed), 1)

        shifted = Violation("src/busy.c", "function", "busy", "cyclomatic_complexity", 2, 1, line=47)
        remaining, suppressed = filter_baselined([shifted], parsed)
        self.assertEqual((remaining, suppressed), ([], 1))
        improved = Violation("src\\busy.c", "function", "busy", "cyclomatic_complexity", 1, 1, line=2)
        remaining, suppressed = filter_baselined([improved], parsed)
        self.assertEqual((remaining, suppressed), ([], 1))
        worsened = Violation("src/busy.c", "function", "busy", "cyclomatic_complexity", 3, 1, line=2)
        remaining, suppressed = filter_baselined([worsened], parsed)
        self.assertEqual((remaining, suppressed), ([worsened], 0))

        same_key = [Violation("src/busy.c", "function", "busy", "cyclomatic_complexity", 2, 1),
                    Violation("src/busy.c", "function", "busy", "cyclomatic_complexity", 2, 1)]
        remaining, suppressed = filter_baselined(same_key, parsed)
        self.assertEqual((len(remaining), suppressed), (1, 1))

    def test_invalid_baseline_is_rejected(self):
        for text in ("not json", "{}", '{"schema":"wrong","violations":[]}',
                     '{"schema":"xlizard-baseline/1","violations":[{"file":"a","scope":"function","name":"f","metric":"ccn","value":1}]}',
                     '{"schema":"xlizard-baseline/1","violations":[{"file":"a","scope":"function","name":"f","metric":"nloc","value":-1}]}'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_baseline(text)

    def test_cli_baseline_suppresses_known_and_fails_on_worsened_or_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "legacy.c"
            src.write_text("int busy(int a) { if (a) return 1; return 0; }\n", encoding="utf-8")
            baseline = root / "xlizard-baseline.json"
            code, _, stderr = run_cli(["-C", "1", "--write-baseline", str(baseline), str(src)])
            self.assertEqual(code, 0)
            self.assertIn("saved 1 warning(s)", stderr)
            document = json.loads(baseline.read_text(encoding="utf-8"))
            self.assertEqual(document["violations"][0]["value"], 2)

            report = root / "new.sarif"
            code, _, stderr = run_cli(["-C", "1", "--baseline", str(baseline), "--sarif", "-o", str(report), str(src)])
            self.assertEqual(code, 0)
            self.assertIn("1 known warning(s) suppressed, 0 new", stderr)
            self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["runs"][0]["results"], [])

            src.write_text("\n\nint busy(int a) { if (a) return 1; return 0; }\n", encoding="utf-8")
            code, _, stderr = run_cli(["-C", "1", "--baseline", str(baseline), "--sarif", "-o", str(report), str(src)])
            self.assertEqual(code, 0)
            self.assertIn("1 known warning(s) suppressed, 0 new", stderr)

            src.write_text("int busy(int a) { if (a) { if (a) return 2; } return 1; return 0; }\n", encoding="utf-8")
            code, _, stderr = run_cli(["-C", "1", "--baseline", str(baseline), "--sarif", "-o", str(report), str(src)])
            self.assertEqual(code, 1)
            self.assertIn("0 known warning(s) suppressed, 1 new", stderr)
            results = json.loads(report.read_text(encoding="utf-8"))["runs"][0]["results"]
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["properties"]["value"], 3)

            src.write_text("int first(int a) { if (a) return 1; return 0; }\nint second(int a) { if (a) return 1; return 0; }\n",
                           encoding="utf-8")
            code, _, stderr = run_cli(["-C", "1", "--baseline", str(baseline), "--sarif", "-o", str(report), str(src)])
            self.assertEqual(code, 1)
            self.assertIn("0 known warning(s) suppressed, 2 new", stderr)  # renamed functions are new; busy disappeared

    def test_cli_baseline_errors_are_clean_and_dont_write_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "ok.c"
            src.write_text("int ok(void) { return 0; }\n", encoding="utf-8")
            bad = root / "bad.json"
            bad.write_text('{"schema":"wrong","violations":[]}', encoding="utf-8")
            out = root / "out.sarif"
            code, _, stderr = run_cli(["--baseline", str(bad), "--sarif", "-o", str(out), str(src)])
            self.assertEqual(code, 2)
            self.assertIn("cannot read baseline", stderr)
            self.assertFalse(out.exists())
            code, _, stderr = run_cli(["--baseline", str(root / "missing.json"), str(src)])
            self.assertEqual(code, 2)
            self.assertIn("cannot read baseline", stderr)
            self.assertNotIn("Traceback", stderr)


class CiArtifactTests(unittest.TestCase):
    def test_action_hook_and_ci_examples_are_present(self):
        root = Path(__file__).resolve().parents[1]
        action = (root / "action.yml").read_text(encoding="utf-8")
        self.assertIn("using: composite", action)
        for name in ("format", "output", "ccn", "arguments", "baseline", "strict", "extra_args"):
            self.assertIn(f"  {name}:", action)
        hooks = (root / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
        self.assertIn("id: xlizard", hooks)
        self.assertIn("language: python", hooks)
        for relative in ("github-actions.yml", "gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile"):
            self.assertTrue((root / "examples" / "ci" / relative).is_file(), relative)
            self.assertIn("xlizard", (root / "examples" / "ci" / relative).read_text(encoding="utf-8"))

    def test_diagnostics_helper_extracts_line_numbers(self):
        info = analyze_source("/* open\n", "x.c")
        diagnostics = collect_diagnostics([info])
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0].filename, "x.c")
        self.assertEqual(diagnostics[0].line, 1)


if __name__ == "__main__":
    unittest.main()
