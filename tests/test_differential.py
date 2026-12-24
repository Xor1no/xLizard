"""Differential checks against upstream Lizard (independent implementation).

Runtime of xLizard stays dependency-free. This test is optional locally and is
executed in a dedicated CI job after `pip install lizard==1.26.2`.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.test_c_language import C_SUITE
from xlizard.analyzer import analyze_source

try:
    import lizard  # type: ignore
except ImportError:  # pragma: no cover - optional dev dependency
    lizard = None

CPP_SUITE = """namespace demo {
class Widget {
public:
    explicit Widget(int x) : value_(x) {}
    ~Widget() {}
    int get() const noexcept { return value_; }
    int operator()(int a) const { return a + value_; }
    bool operator<(const Widget& other) const { return value_ < other.value_; }
    int compute(int a, bool flag) {
        int total = 0;
        for (int i = 0; i < a; ++i) { if (flag && i > 2) total += i; }
        return total ? total : 0;
    }
private: int value_;
};
}
"""


def normalize(name: str) -> str:
    return "".join(name.split())


@unittest.skipUnless(lizard is not None, "upstream lizard is not installed (differential dev test)")
class DifferentialLizardTests(unittest.TestCase):
    def compare(self, source: str, filename: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / filename
            path.write_text(source, encoding="utf-8")
            upstream = lizard.analyze_file(str(path))
        ours = analyze_source(source, filename)
        ours_rows = [(normalize(f.name), f.ccn, f.parameter_count) for f in ours.functions]
        upstream_rows = [
            (normalize(f.name), f.cyclomatic_complexity, f.parameter_count)
            for f in upstream.function_list
        ]
        self.assertEqual(ours_rows, upstream_rows)

    def test_ccn_and_parameters_match_upstream_on_c_suite(self):
        self.compare(C_SUITE, "suite.c")

    def test_ccn_and_parameters_match_upstream_on_cpp_suite(self):
        self.compare(CPP_SUITE, "suite.cpp")

    def test_ccn_and_parameters_match_upstream_on_demo(self):
        demo = Path(__file__).resolve().parents[1] / "examples" / "demo.cpp"
        self.compare(demo.read_text(encoding="utf-8"), "demo.cpp")


if __name__ == "__main__":
    unittest.main()
