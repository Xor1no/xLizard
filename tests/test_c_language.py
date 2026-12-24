"""Dedicated C coverage: compiled fixtures plus exact metric expectations."""

from __future__ import annotations

import shutil
import subprocess
import unittest

from xlizard.analyzer import analyze_source

GCC = shutil.which("gcc")

C_SUITE = r"""
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>

#define SQUARE(x) ((x) * (x))
#define ACCUMULATE(a, b) do { \
    (a) += (b); \
} while (0)

typedef int (*binary_op)(int, int);
typedef struct Point { int x; int y; } Point;
typedef enum Color { RED, GREEN = 3, BLUE } Color;

static int add(int a, int b) { return a + b; }

int sum_variadic(int count, ...) {
    va_list args;
    va_start(args, count);
    int total = 0;
    for (int i = 0; i < count; ++i) {
        total += va_arg(args, int);
    }
    va_end(args);
    return total;
}

int apply(binary_op op, int left, int right) { return op(left, right); }

int old_style(a, b)
int a;
int b;
{
    return a * b;
}

Point make_point(int x, int y) {
    return (Point){ .x = x, .y = y };
}

int dot(const Point *left, const Point *right) {
    if (left == NULL || right == NULL) {
        return 0;
    }
    return left->x * right->x + left->y * right->y;
}

void scale(double *restrict out, const double *restrict in, size_t n, double factor) {
    for (size_t i = 0; i < n; ++i) {
        out[i] = in[i] * factor;
    }
}

int classify(int value) {
    switch (value) {
        case 0: return 10;
        case 1: return 20;
        default: break;
    }
    if (value < 0) goto negative;
    return classify(value - 1);
negative:
    return -1;
}

int generic_kind(int value) {
    return _Generic(value, int: 1, double: 2, default: 0);
}

int conditional(int value) {
#ifdef ENABLED
    if (value > 0) return 1;
#elif defined(ALTERNATE)
    if (value < 0) return -1;
#endif
    (void)value;
    return 0;
}
"""


class CCompiledFixtureTests(unittest.TestCase):
    @unittest.skipUnless(GCC, "gcc is not installed")
    def test_fixture_compiles_as_c11_and_c17_with_strict_warnings(self):
        for standard in ("c11", "c17"):
            completed = subprocess.run(
                [GCC, f"-std={standard}", "-pedantic", "-Wall", "-Wextra", "-Werror",
                 "-fsyntax-only", "-x", "c", "-"],
                input=C_SUITE, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=30,
            )
            self.assertEqual(completed.returncode, 0, msg=completed.stderr)

    def test_function_detection_parameters_and_ccn(self):
        result = analyze_source(C_SUITE, "suite.c", language="c")
        expected = {
            "add": (2, 1),
            "sum_variadic": (1, 2),
            "apply": (3, 1),
            "old_style": (2, 1),
            "make_point": (2, 1),
            "dot": (2, 3),
            "scale": (4, 2),
            "classify": (1, 4),
            "generic_kind": (1, 1),
            "conditional": (1, 5),
        }
        actual = {f.name: (f.parameter_count, f.ccn) for f in result.functions}
        self.assertEqual(actual, expected)
        self.assertEqual(result.diagnostics, ())
        self.assertEqual(result.conditional_statements, 7)
        self.assertEqual(result.logical_operators, 1)
        self.assertEqual(result.pointer_operations, 9)
        self.assertEqual(result.preprocessor_directives, 9)
        self.assertEqual(result.max_block_depth, 1)
        self.assertEqual(result.function_count, 10)
        self.assertEqual(result.language, "c")

    def test_kr_definition_spans_and_following_function(self):
        source = "int mul(a, b)\nint a, b;\n{\n    return a * b;\n}\nint after(void) { return 1; }\n"
        result = analyze_source(source, "kr.c", language="c")
        self.assertEqual([f.name for f in result.functions], ["mul", "after"])
        mul, after = result.functions
        self.assertEqual((mul.start_line, mul.end_line, mul.parameter_count), (1, 5, 2))
        self.assertEqual(mul.max_block_depth, 0)
        self.assertEqual(after.parameter_count, 0)

    @unittest.skipUnless(GCC, "gcc is not installed")
    def test_c99_constructs_compile_and_analyze(self):
        source = r"""
#include <stddef.h>
struct Pair { int first; int second; };
static inline int pick(int flag) {
    int values[3] = { [0] = 4, [2] = 9 };
    return flag ? values[0] : values[2];
}
int handler(int which) {
    (void)which;
    return 0;
}
size_t stride(const struct Pair *items, size_t count) {
    return count ? (size_t)items[0].first : 0;
}
"""
        completed = subprocess.run(
            [GCC, "-std=c99", "-pedantic", "-Wall", "-Wextra", "-Werror",
             "-fsyntax-only", "-x", "c", "-"],
            input=source, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr)
        result = analyze_source(source, "c99.c", language="c")
        self.assertEqual([f.name for f in result.functions], ["pick", "handler", "stride"])
        self.assertEqual(result.functions[0].ccn, 2)
        self.assertEqual(result.functions[2].parameter_count, 2)
        self.assertGreaterEqual(result.functions[2].ccn, 2)

    def test_function_pointer_declarations_do_not_become_functions(self):
        source = """typedef void (*callback)(int);
callback global_handler = 0;
extern int (*get_handler(void))(int);
int real(int value) { return value; }
"""
        result = analyze_source(source, "pointers.c", language="c")
        self.assertEqual([f.name for f in result.functions], ["real"])

    def test_c_keywords_and_identifiers(self):
        source = """int f(int value) {
    int and = value;
    int or = and + 1;
    return or;
}
"""
        result = analyze_source(source, "tokens.c", language="c")
        self.assertEqual(result.functions[0].ccn, 1)
        self.assertEqual(result.logical_operators, 0)
        self.assertEqual(result.conditional_statements, 0)

    def test_headers_use_c_mode_for_plain_h(self):
        source = "#ifndef API_H\n#define API_H\nint api(int x) { return x ? 1 : 0; }\n#endif\n"
        result = analyze_source(source, "api.h")
        self.assertEqual(result.language, "c")
        self.assertEqual(result.functions[0].ccn, 2)
        self.assertEqual(result.functions[0].name, "api")


if __name__ == "__main__":
    unittest.main()
