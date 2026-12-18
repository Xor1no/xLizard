import os
import tempfile
import unittest
from pathlib import Path

from xlizard.analyzer import analyze_source
from xlizard.discovery import DiscoveryError, discover_files
from xlizard.models import FunctionInfo
from xlizard.thresholds import (
    DEFAULT_THRESHOLDS, build_thresholds, check_thresholds, filter_whitelisted,
    load_whitelist, sort_violations,
)


class ThresholdTests(unittest.TestCase):
    def test_defaults_and_cli_overrides(self):
        self.assertEqual(build_thresholds(), DEFAULT_THRESHOLDS)
        t = build_thresholds(ccn=5, length=50, arguments=2)
        self.assertEqual(t["cyclomatic_complexity"], 5)
        self.assertEqual(t["length"], 50)
        self.assertEqual(t["parameter_count"], 2)
        self.assertEqual(t["nloc"], 100)
        t = build_thresholds(ccn=5, arguments=7, overrides={"cyclomatic_complexity": 7, "pointer_operations": 1})
        self.assertEqual(t["cyclomatic_complexity"], 7)
        self.assertEqual(t["parameter_count"], 7)
        self.assertEqual(t["pointer_operations"], 1)
        self.assertEqual(t["nloc"], 100)

    def test_invalid_override_is_rejected(self):
        with self.assertRaises(ValueError):
            build_thresholds(overrides={"no_such_metric": 1})
        with self.assertRaises(ValueError):
            build_thresholds(overrides={"nloc": -1})

    def test_function_and_file_violations_are_separate(self):
        info = analyze_source(
            "int busy(int a, int b) { if (a && b) return 1; return 0; }\n",
            "one.c",
        )
        violations = check_thresholds([info], build_thresholds(
            ccn=1, arguments=1, overrides={"logical_operators": 0, "pointer_operations": 0}))
        keys = {(v.scope, v.metric) for v in violations}
        self.assertIn(("function", "cyclomatic_complexity"), keys)
        self.assertIn(("function", "parameter_count"), keys)
        self.assertIn(("file", "logical_operators"), keys)
        self.assertNotIn(("file", "max_block_depth"), keys)

    def test_disabled_function_produces_no_function_violations(self):
        info = analyze_source(
            "// XLIZARD_DISABLE\nint busy(int a) { if (a) return 1; return 0; }\n// XLIZARD_ENABLE\n",
            "off.c",
        )
        self.assertEqual(check_thresholds([info], build_thresholds(ccn=1)), [])

    def test_exact_threshold_does_not_trigger(self):
        info = analyze_source("int f(int a) { return a; }\n", "x.c")
        self.assertEqual(check_thresholds([info], build_thresholds(ccn=1, arguments=1)), [])

    def test_whitelist_function_and_wildcards(self):
        info = analyze_source("int busy(int a, int b) { if (a && b) return 1; return 0; }\n", "src/one.c")
        rules = build_thresholds(ccn=1, arguments=1)
        violations = check_thresholds([info], rules)
        self.assertTrue(violations)
        self.assertEqual(filter_whitelisted(violations, [(None, frozenset({"busy"}))]), [])
        self.assertEqual(filter_whitelisted(violations, [("src/one.c", frozenset({"*"}))]), [])
        self.assertEqual(filter_whitelisted(violations, [("other.c", frozenset({"busy"}))]), violations)

    def test_whitelist_file_round_trip_and_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "white.txt"
            path.write_text("# comment\nsrc/one.c:busy\nfree_name\n", encoding="utf-8")
            entries = load_whitelist(path)
        self.assertEqual(entries[0][0], os.path.normcase(os.path.normpath("src/one.c")))
        self.assertIn("busy", entries[0][1])
        self.assertIsNone(entries[1][0])
        self.assertIn("free_name", entries[1][1])

    def test_sort_prioritises_requested_metric(self):
        info = analyze_source("int busy(int a, int b) { if (a) return 1; return 0; }\n", "x.c")
        violations = check_thresholds([info], build_thresholds(ccn=0, arguments=0))
        ordered = sort_violations(violations, ["parameter_count"])
        self.assertEqual(ordered[0].metric, "parameter_count")


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        files = [
            "src/a.c", "src/b.cpp", "include/api.h", "src/template.ipp",
            ".git/ignored.c", "venv/ignored.c", "node_modules/pkg/ignored.cpp",
            "build/generated.c", "src/readme.txt", "src/old.bak",
        ]
        for relative in files:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("int x;\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def rel(self, paths):
        return [os.path.relpath(p, self.root).replace("\\", "/") for p in paths]

    def test_recursive_discovery_sorted_and_default_exclusions(self):
        result = discover_files([str(self.root)])
        self.assertEqual(self.rel(result.files), [
            "build/generated.c", "include/api.h", "src/a.c", "src/b.cpp",
            "src/template.ipp",
        ])
        self.assertEqual(result.warnings, [])

    def test_exclude_patterns_and_languages(self):
        result = discover_files([str(self.root)], exclude_patterns=["*.bak", "*/build/*"],
                                languages=["cpp"])
        self.assertEqual(self.rel(result.files), [
            "include/api.h", "src/b.cpp", "src/template.ipp",
        ])
        result = discover_files([str(self.root)], languages=["c"])
        self.assertEqual(self.rel(result.files), ["build/generated.c", "include/api.h", "src/a.c"])

    def test_explicit_file_and_overlapping_paths_are_deduplicated(self):
        explicit = str(self.root / "src" / "a.c")
        result = discover_files([explicit, str(self.root), str(self.root / "src")])
        self.assertEqual(self.rel(result.files).count("src/a.c"), 1)

    def test_unknown_extension_is_ignored_but_missing_path_errors(self):
        result = discover_files([str(self.root / "src" / "readme.txt")])
        self.assertEqual(result.files, [])
        with self.assertRaises(DiscoveryError):
            discover_files([str(self.root / "missing")])
        with self.assertRaises(ValueError):
            discover_files([str(self.root)], languages=["java"])

    def test_extra_excluded_dirs(self):
        result = discover_files([str(self.root)], excluded_dirs={"build"})
        self.assertNotIn("build/generated.c", self.rel(result.files))


if __name__ == "__main__":
    unittest.main()
