"""Regression reproductions for the independent QA report (D1-D12)."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from xlizard.analyzer import analyze_source
from xlizard.cli import main
from xlizard.lexer import lex
from xlizard.reporting.html import render_html
from xlizard.thresholds import build_thresholds, check_thresholds

GCC = shutil.which("gcc")
GPP = shutil.which("g++")


def compile_ok(testcase, compiler, language, standard, source):
    if compiler is None:
        return
    completed = subprocess.run(
        [compiler, f"-std={standard}", "-fsyntax-only", "-x", language, "-"],
        input=source, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=30,
    )
    testcase.assertEqual(completed.returncode, 0, msg=completed.stderr)


class QARegressionTests(unittest.TestCase):
    def test_d1_template_return_type_with_parentheses(self):
        source = (
            "#include <functional>\n"
            "std::function<void()> make_void() { return []() {}; }\n"
            "std::function<int(int)> make_adder(int x) { return [x](int y) { return x + y; }; }\n"
        )
        compile_ok(self, GPP, "c++", "c++20", source)
        result = analyze_source(source, "d1.cpp")
        self.assertEqual([(f.name, f.parameter_count, f.ccn) for f in result.functions],
                         [("make_void", 0, 1), ("make_adder", 1, 1)])
        self.assertEqual(result.diagnostics, ())

    def test_d2_rvalue_refs_in_range_for_lambda_params_and_if_init(self):
        range_for = (
            "#include <vector>\n"
            "int total(const std::vector<int>& v) {\n"
            "    int s = 0;\n"
            "    for (auto&& x : v) { s += x; }\n"
            "    return s;\n"
            "}\n"
        )
        compile_ok(self, GPP, "c++", "c++20", range_for)
        result = analyze_source(range_for, "range.cpp")
        self.assertEqual(result.functions[0].ccn, 2)
        self.assertEqual(result.logical_operators, 0)
        self.assertEqual(result.functions[0].max_block_depth, 1)

        lambdas = (
            "int call() {\n"
            "    auto f = [](int&& x) { return x; };\n"
            "    auto g = [](auto&& x) { return x; };\n"
            "    return f(1) + g(2);\n"
            "}\n"
        )
        compile_ok(self, GPP, "c++", "c++20", lambdas)
        result = analyze_source(lambdas, "lambda.cpp")
        self.assertEqual([(f.name, f.ccn) for f in result.functions], [("call", 1)])
        self.assertEqual(result.logical_operators, 0)

        structured = (
            "struct Pair { int a; int b; };\n"
            "Pair get() { return {1, 2}; }\n"
            "int check() {\n"
            "    if (auto&& [a, b] = get(); a && b) return 1;\n"
            "    return 0;\n"
            "}\n"
        )
        compile_ok(self, GPP, "c++", "c++20", structured)
        result = analyze_source(structured, "binding.cpp")
        self.assertEqual({f.name: f.ccn for f in result.functions}, {"get": 1, "check": 3})
        self.assertEqual(result.logical_operators, 1)

    def test_d3_function_try_block_is_one_function_with_catches(self):
        source = (
            "int guarded(int x) try {\n"
            "    if (x) throw x;\n"
            "    return 0;\n"
            "} catch (int) {\n"
            "    return 1;\n"
            "} catch (...) {\n"
            "    return 2;\n"
            "}\n"
        )
        compile_ok(self, GPP, "c++", "c++20", source)
        result = analyze_source(source, "guarded.cpp")
        self.assertEqual([(f.name, f.start_line, f.end_line, f.ccn, f.parameter_count)
                          for f in result.functions],
                         [("guarded", 1, 8, 4, 1)])
        self.assertEqual(result.functions[0].nloc, 8)
        self.assertEqual(result.functions[0].max_block_depth, 1)
        self.assertEqual(result.conditional_statements, 3)
        self.assertEqual(result.function_count, 1)

    def test_d4_gnu_attribute_after_prototype_does_not_swallow_next_function(self):
        source = (
            "void first(void) __attribute__((cold));\n"
            "void second(void) { if (1) return; }\n"
        )
        compile_ok(self, GCC, "c", "c17", source)
        result = analyze_source(source, "attr.c", language="c")
        self.assertEqual([(f.name, f.start_line, f.end_line, f.ccn) for f in result.functions],
                         [("second", 2, 2, 2)])

    def test_d5_disabled_functions_do_not_count_for_function_count_threshold(self):
        source = (
            "void a(void) {}\n// XLIZARD_DISABLE\nvoid b(void) {}\nvoid c(void) {}\n"
            "// XLIZARD_ENABLE\nvoid d(void) {}\n"
        )
        info = analyze_source(source, "disabled.c", language="c")
        self.assertEqual((info.active_function_count, info.disabled_function_count, info.function_count),
                         (2, 2, 4))
        self.assertEqual(info.metric_values()["function_count"], 2)
        at_limit = check_thresholds([info], build_thresholds(overrides={"function_count": 2}))
        self.assertEqual(at_limit, [])  # two active functions are allowed, disabled ones ignored
        below = check_thresholds([info], build_thresholds(overrides={"function_count": 1}))
        self.assertEqual([(v.metric, v.value) for v in below], [("function_count", 2)])
        self.assertEqual(below[0].threshold, 1)

    def test_d6_html_respects_whitelisted_violations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.c").write_text("int busy(int x) { if (x && x > 1) return 1; return 0; }\n", encoding="utf-8")
            (root / "quiet.c").write_text("int quiet(void) { return 0; }\n", encoding="utf-8")
            (root / "b.c").write_text("int bad(int x) { if (x && x > 1) return 1; return 0; }\n", encoding="utf-8")
            (root / "c.cpp").write_text("int cppfn(int x) { if (x && x > 1) return 1; return 0; }\n", encoding="utf-8")
            white = root / "white.txt"
            white.write_text(f"{(root / 'a.c')}:busy\n{(root / 'b.c')}:*\n", encoding="utf-8")
            html_path = root / "report.html"
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(["-C", "1", "-W", str(white), "--html", "-o", str(html_path), str(root)])
            self.assertEqual(code, 1)
            html = html_path.read_text(encoding="utf-8")
            data = json.loads(re.search(r"const XLIZARD_DATA = (\{.*?\});", html, re.S).group(1))
            self.assertEqual(data["problem_files"], 1)
            # Report should still contain exactly one row marked as problem functions for the directory.
            self.assertIn(">cppfn<", html)  # top complex functions include active function name in this fixture data
            text = json.dumps(data["files"])
            self.assertIn("cppfn", text)

    def test_d7_out_of_line_destructor_names(self):
        plain = "struct S { ~S(); };\nS::~S() {}\n"
        compile_ok(self, GPP, "c++", "c++20", plain)
        self.assertEqual([f.name for f in analyze_source(plain, "dtor.cpp").functions], ["S::~S"])
        namespaced = "namespace n { struct S { ~S(); }; S::~S() {} }\n"
        self.assertEqual([f.name for f in analyze_source(namespaced, "dtor_n.cpp").functions], ["n::S::~S"])
        templated = "template<class T> struct S { ~S(); };\ntemplate<class T> S<T>::~S() {}\n"
        self.assertEqual([f.name for f in analyze_source(templated, "dtor_t.cpp").functions], ["S<T>::~S"])

    def test_d8_anonymous_struct_typedef_alias_is_a_known_type(self):
        source = "typedef struct { int x; } mytype;\nint use(void) {\n    mytype *q = 0;\n    return q != 0;\n}\n"
        compile_ok(self, GCC, "c", "c17", source)
        self.assertEqual(analyze_source(source, "typedef.c", language="c").pointer_operations, 1)
        named = "typedef struct Inner { int x; } mytype;\nint use(void) { mytype *q = 0; return q != 0; }\n"
        self.assertEqual(analyze_source(named, "typedef2.c", language="c").pointer_operations, 1)

    def test_d9_parameter_default_with_less_than(self):
        source = (
            "#include <vector>\n"
            "constexpr int x = 1, y = 2;\n"
            "void f(int a = x < y, int b = 2) {}\n"
            "void g(int a = x < y, std::vector<int> b = {}) {}\n"
        )
        compile_ok(self, GPP, "c++", "c++20", source)
        result = analyze_source(source, "default.cpp")
        self.assertEqual([(f.name, f.parameter_count) for f in result.functions],
                         [("f", 2), ("g", 2)])

    def test_d10_trailing_requires_expression_is_not_the_body(self):
        source = (
            "template <typename T>\n"
            "void f(T x) requires requires { sizeof(T); } {\n"
            "    if (x) return;\n"
            "}\n"
            "int g() { return 1; }\n"
        )
        compile_ok(self, GPP, "c++", "c++20", source)
        result = analyze_source(source, "requires.cpp")
        functions = {f.name: f for f in result.functions}
        self.assertEqual(list(functions), ["f", "g"])
        self.assertEqual((functions["f"].end_line, functions["f"].ccn), (4, 2))
        self.assertEqual((functions["g"].start_line, functions["g"].end_line, functions["g"].ccn), (5, 5, 1))

    def test_d11_directive_comments_digraphs_and_identifier_splice(self):
        comments = "#include <stdio.h> // why\n#define X 1 /* note */\nint f(void) { return 0; }\n"
        lexed = lex(comments)
        self.assertEqual(sorted(lexed.comment_lines), [1, 2])
        info = analyze_source(comments, "directives.c", language="c")
        self.assertEqual((info.comment_lines, info.lines_of_code, info.comment_percentage), (2, 3, 40.0))

        digraph = "%:define X 1\n%:ifdef X\nint f(void) { return X; }\n%:endif\n"
        info = analyze_source(digraph, "digraph.c", language="c")
        self.assertEqual(info.preprocessor_directives, 3)
        self.assertEqual([(f.name, f.start_line, f.end_line, f.nloc) for f in info.functions],
                         [("f", 3, 3, 1)])

        commented_cond = "int f(int x) {\n# /* note */ if defined(A)\n    return 1;\n# endif\n    return 0;\n}\n"
        info = analyze_source(commented_cond, "cond.c", language="c")
        self.assertEqual((info.functions[0].ccn, info.preprocessor_directives), (2, 2))

        spliced = "int f(int x) {\n    i\\\nf (x) return 1;\n    return 0;\n}\n"
        lexed = lex(spliced)
        self.assertIn(("if", 2, 3), [(t.value, t.line, t.end_line) for t in lexed.tokens if t.kind == "ident"])
        self.assertEqual(analyze_source(spliced, "splice.c", language="c").functions[0].ccn, 2)

    def test_d12_cli_empty_input_file_invalid_bytes_and_negative_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty = root / "empty.txt"
            empty.write_text("\n  \n", encoding="utf-8")
            out = root / "out.csv"
            code = main(["-f", str(empty), "-o", str(out)])
            self.assertEqual(code, 0)
            rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
            self.assertEqual(rows, [["file", "function", "signature", "start_line", "end_line", "nloc",
                                     "cyclomatic_complexity", "token_count", "parameter_count",
                                     "length", "max_block_depth", "disabled"]])
            bad = root / "bad.txt"
            bad.write_bytes(b"\x98\n")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = main(["-f", str(bad), "-o", str(root / "bad.csv")])
            self.assertEqual(code, 2)
            self.assertIn("cannot read input file", stderr.getvalue())
            empty_dir = root / "emptydir"
            empty_dir.mkdir()
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = main(["-t", "-1", str(empty_dir)])
            self.assertEqual(code, 2)
            self.assertIn("threads", stderr.getvalue())

    def test_n1_uppercase_variables_in_if_conditions_stay_expressions(self):
        source = (
            "int Foo = 1, bar = 1;\n"
            "int Size = 4, count = 2;\n"
            "int f() { if (Foo && bar) return 1; return 0; }\n"
            "int g() { if (Size * count > 0) return 1; return 0; }\n"
        )
        compile_ok(self, GPP, "c++", "c++20", source)
        result = analyze_source(source, "uppercase.cpp")
        functions = {f.name: f for f in result.functions}
        self.assertEqual((functions["f"].ccn, functions["g"].ccn), (3, 2))
        self.assertEqual(result.logical_operators, 1)
        self.assertEqual(result.pointer_operations, 0)

    def test_n2_function_pointer_typedef_alias_remains_known(self):
        source = (
            "typedef int (*callback)();\n"
            "int use(void) { callback *pp = 0; return pp != 0; }\n"
        )
        compile_ok(self, GCC, "c", "c17", source)
        self.assertEqual(analyze_source(source, "callback.c", language="c").pointer_operations, 2)

    def test_n1b_logical_and_with_function_call_rhs_stays_expression(self):
        source = (
            "int Foo = 1;\n"
            "int bar(int);\n"
            "int f() { if (Foo && bar(1)) return 1; return 0; }\n"
        )
        compile_ok(self, GPP, "c++", "c++20", source)
        result = analyze_source(source, "call_rhs.cpp")
        self.assertEqual([(f.name, f.ccn) for f in result.functions], [("f", 3)])
        self.assertEqual(result.logical_operators, 1)

    def test_n1c_for_conditions_and_direct_initialized_rvalue_references(self):
        for_conditions = (
            "int Foo = 1;\n"
            "int bar(int);\n"
            "int f() { for (; Foo && bar(1); ) return 1; return 0; }\n"
            "int g() { for (int i = 0; Foo && bar(i); ++i) { if (i) break; } return 0; }\n"
        )
        compile_ok(self, GPP, "c++", "c++20", for_conditions)
        result = analyze_source(for_conditions, "for_conditions.cpp")
        self.assertEqual({f.name: f.ccn for f in result.functions}, {"f": 3, "g": 4})
        self.assertEqual(result.logical_operators, 2)
        self.assertEqual(result.conditional_statements, 3)  # for + for + if

        direct_init = (
            "int direct_if() { if (int&& x(1); x) return 1; return 0; }\n"
            "int direct_brace() { if (int&& x{1}; x) return 1; return 0; }\n"
            "int direct_for() { for (int&& x(1); x; ) return 1; return 0; }\n"
        )
        compile_ok(self, GPP, "c++", "c++20", direct_init)
        result = analyze_source(direct_init, "direct_init.cpp")
        self.assertEqual({f.name: f.ccn for f in result.functions},
                         {"direct_if": 2, "direct_brace": 2, "direct_for": 2})
        self.assertEqual(result.logical_operators, 0)


if __name__ == "__main__":
    unittest.main()
