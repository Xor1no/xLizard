import os
import tempfile
import unittest
from pathlib import Path

from xlizard.api import analyze_paths
from xlizard.reporting.common import (
    atomic_write_text, basename, dirname, json_for_script, terminal_safe,
)
from xlizard.reporting.text import format_text, format_warnings_clang, format_warnings_msvs
from xlizard.thresholds import build_thresholds, check_thresholds


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relative, content, encoding="utf-8"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode(encoding))
        return path

    def test_analyze_paths_sequential_and_threaded_match(self):
        self.write("src/a.c", "int add(int a, int b) { return a + b; }\n")
        self.write("src/b.cpp", "namespace n { int f() { return 1; } }\n")
        one = analyze_paths([str(self.root)], threads=1)
        many = analyze_paths([str(self.root)], threads=2)
        self.assertEqual([f.filename for f in one.files], [f.filename for f in many.files])
        self.assertEqual([len(f.functions) for f in one.files], [1, 1])
        self.assertEqual([f.functions[0].name for f in one.files], ["add", "n::f"])
        zero = analyze_paths([str(self.root)], threads=0)
        self.assertEqual(len(zero.files), 2)
        with self.assertRaises(ValueError):
            analyze_paths([str(self.root)], threads=-1)

    def test_bom_and_cp1251_are_decoded(self):
        self.write("bom.c", "int f(void) { return 1; }\n", encoding="utf-8-sig")
        path = self.root / "cp.c"
        path.write_bytes("// комментарий\nint g(void) { return 1; }\n".encode("cp1251"))
        run = analyze_paths([str(self.root)])
        self.assertEqual(sorted(f.functions[0].name for f in run.files), ["f", "g"])
        cp = next(f for f in run.files if f.filename.endswith("cp.c"))
        self.assertEqual(cp.comment_lines, 1)

    def test_oversized_file_skipped_with_warning(self):
        self.write("big.c", "int f(void) { return 1; }\n")
        run = analyze_paths([str(self.root)], max_file_size=5)
        self.assertEqual(run.files, [])
        self.assertTrue(any("maximum size" in w for w in run.warnings))

    def test_broken_file_does_not_abort_others(self):
        bad = self.root / "bad.c"
        bad.write_bytes(b"\x00\x01\x02 int x;\n")
        self.write("ok.c", "int ok(void) { return 1; }\n")
        run = analyze_paths([str(self.root)])
        self.assertEqual([Path(f.filename).name for f in run.files], ["bad.c", "ok.c"])

    def test_unbalanced_braces_are_diagnostic_not_crash(self):
        self.write("broken.c", "int broken(void) { return 0;\nint x;\n")
        run = analyze_paths([str(self.root)])
        self.assertEqual(len(run.files), 1)
        self.assertTrue(run.files[0].diagnostics)


class CommonFormattingTests(unittest.TestCase):
    def test_path_helpers_work_for_windows_and_posix(self):
        self.assertEqual(basename("a\\b\\c.c"), "c.c")
        self.assertEqual(dirname("a\\b\\c.c"), "a/b")
        self.assertEqual(dirname("c.c"), ".")
        self.assertEqual(basename("a/b/c.c"), "c.c")

    def test_terminal_safe_neutralizes_ansi_and_newlines(self):
        value = "evil\x1b[31mred\x1b[0m\nname"
        cleaned = terminal_safe(value)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("\n", cleaned)
        self.assertIn("\\x1b", cleaned)
        self.assertIn("\\n", cleaned)

    def test_json_for_script_escapes_markup(self):
        encoded = json_for_script({"name": "</script><img src=x onerror=1>&\u2028"})
        self.assertNotIn("<", encoded)
        self.assertNotIn(">", encoded)
        self.assertNotIn("&", encoded)
        self.assertNotIn("\u2028", encoded)
        import json
        self.assertEqual(json.loads(encoded)["name"], "</script><img src=x onerror=1>&\u2028")

    def test_atomic_write_replaces_and_cleans_temporary(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "report.html"
            atomic_write_text(target, "one")
            atomic_write_text(target, "two\u2603")
            self.assertEqual(target.read_text(encoding="utf-8"), "two\u2603")
            self.assertEqual(os.listdir(target.parent), ["report.html"])

    def test_text_report_and_warning_formats(self):
        src = "int busy(int a, int b) { if (a && b) return 1; return 0; }\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.c"
            path.write_text(src, encoding="utf-8")
            run = analyze_paths([str(path)])
        violations = check_thresholds(run.files, build_thresholds(ccn=1, arguments=1))
        text = format_text(run.files, violations)
        self.assertIn("busy", text)
        self.assertIn("Warnings: 2", text)
        self.assertIn("cyclomatic_complexity", text)
        self.assertIn(": warning: busy", format_warnings_clang(violations))
        self.assertIn("(1): warning: busy", format_warnings_msvs(violations))


if __name__ == "__main__":
    unittest.main()
