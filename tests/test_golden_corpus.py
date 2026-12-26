"""Compiled golden corpus with fixed expected C/C++ metrics."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from xlizard.analyzer import analyze_file

ROOT = Path(__file__).resolve().parent / "golden"
GCC = shutil.which("gcc")
GPP = shutil.which("g++")


@unittest.skipUnless(GCC and GPP, "gcc and g++ are required for the golden corpus")
class GoldenCorpusTests(unittest.TestCase):
    def _compile(self, compiler, standard, path):
        completed = subprocess.run(
            [compiler, f"-std={standard}", "-fsyntax-only", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr)

    def test_fixtures_compile(self):
        self._compile(GPP, "c++20", ROOT / "cpp20_features.cpp")
        self._compile(GCC, "c11", ROOT / "atomic.c")
        self._compile(GCC, "c2x", ROOT / "bitint.c")
        self._compile(GCC, "c17", ROOT / "function_pointer.c")

    def test_metrics_match_golden_values(self):
        expected = json.loads((ROOT / "expected.json").read_text(encoding="utf-8"))
        for filename, spec in expected.items():
            with self.subTest(file=filename):
                info = analyze_file(ROOT / filename)
                self.assertEqual(info.language, spec["language"])
                self.assertEqual(info.diagnostics, ())
                actual = {fn.name: fn for fn in info.functions}
                self.assertEqual(list(actual), list(spec["functions"]))
                for name, metrics in spec["functions"].items():
                    fn = actual[name]
                    self.assertEqual(fn.ccn, metrics["ccn"], name)
                    self.assertEqual(fn.cognitive_complexity, metrics["cognitive"], name)
                    self.assertEqual(fn.parameter_count, metrics["params"], name)
                    if "start_line" in metrics:
                        self.assertEqual((fn.start_line, fn.end_line),
                                         (metrics["start_line"], metrics["end_line"]), name)


if __name__ == "__main__":
    unittest.main()
