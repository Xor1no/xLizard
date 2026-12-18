import unittest

from xlizard.analyzer import analyze_source


def by_name(result):
    return {f.name: f for f in result.functions}


class CBasicsTests(unittest.TestCase):
    def test_function_metrics_and_file_metrics(self):
        src = "\n".join([
            "int add(int a, int b) {",
            "    return a + b; // inline comment",
            "}",
            "/* block */",
            "int main(void) {",
            "    return add(1, 2);",
            "}",
            "",
        ])
        result = analyze_source(src, "demo.c")
        self.assertEqual([f.name for f in result.functions], ["add", "main"])
        add, main = result.functions
        self.assertEqual((add.start_line, add.end_line), (1, 3))
        self.assertEqual((add.nloc, add.parameter_count, add.ccn), (3, 2, 1))
        self.assertEqual(add.parameters, ("int a", "int b"))
        self.assertEqual((main.start_line, main.end_line), (5, 7))
        self.assertEqual(main.parameter_count, 0)
        self.assertEqual(result.total_lines, 7)
        self.assertEqual(result.lines_of_code, 6)
        self.assertEqual(result.comment_lines, 2)
        self.assertEqual(result.pure_comment_lines, 1)
        self.assertEqual(result.mixed_lines, 1)
        self.assertEqual(result.blank_lines, 0)
        self.assertEqual(result.comment_percentage, round(2 / 8 * 100, 2))
        self.assertEqual(result.function_count, 2)
        self.assertEqual(result.diagnostics, ())

    def test_decisions_ccn_and_statement_counts(self):
        src = """int decisions(int x) {
    int r = 0;
    if (x > 0) r++;
    for (int i = 0; i < x; i++) { r += i; }
    while (r > 100) { r--; }
    switch (x) {
    case 1: r = 2; break;
    case 2: r = 3; break;
    default: r = 0;
    }
    do { r++; } while (r < 3);
    r = (x && r) ? r : 0;
    return r;
}
"""
        result = analyze_source(src, "decisions.c")
        function = result.functions[0]
        self.assertEqual(function.name, "decisions")
        self.assertEqual(function.ccn, 9)
        self.assertEqual(result.logical_operators, 1)
        self.assertEqual(result.conditional_statements, 6)
        self.assertEqual(function.max_block_depth, 1)

    def test_prototypes_globals_and_macros_are_not_functions(self):
        src = """int proto(int x);
int (*callback)(int);
int table[] = {1, 2, 3};
#define MAKE_FUNC(name) int name(void) { return 0; }
int real(void) { return 0; }
"""
        result = analyze_source(src, "decls.c")
        self.assertEqual([f.name for f in result.functions], ["real"])
        self.assertEqual(result.preprocessor_directives, 1)

    def test_parameter_forms(self):
        src = """int empty() { return 0; }
int explicitly_void(void) { return 0; }
int variadic(const char *fmt, ...) { return 0; }
int apply(int (*fn)(int, int), int a) { return fn(a, a); }
"""
        functions = by_name(analyze_source(src, "params.c"))
        self.assertEqual(functions["empty"].parameter_count, 0)
        self.assertEqual(functions["explicitly_void"].parameter_count, 0)
        self.assertEqual(functions["variadic"].parameter_count, 1)
        self.assertEqual(functions["apply"].parameter_count, 2)

    def test_brace_depth_ignores_outer_body(self):
        src = """int depth(int x) {
    if (x) {
        for (;;) {
            { int y = 0; }
        }
    }
    return 0;
}
"""
        result = analyze_source(src, "depth.c")
        self.assertEqual(result.functions[0].max_block_depth, 3)
        self.assertEqual(result.max_block_depth, 3)

    def test_pointer_operations_do_not_count_arithmetic_or_bitwise(self):
        src = """struct Point { int x; };
typedef unsigned long word;
int demo(int a, int b) {
    int *p = &a;
    int value = a * b;
    int mask = a & b;
    int sum = a + b;
    p = &b;
    int borrowed = *p;
    word w = 0;
    Point *pt = 0;
    pt->x = 1;
    int *q = p;
    return value + mask + sum + borrowed + (int)w;
}
"""
        result = analyze_source(src, "pointers.c")
        self.assertEqual(result.pointer_operations, 7)

    def test_logical_operators_exclude_comparisons(self):
        src = """int logic(int a, int b) {
    int r = a && b;
    r = a || b;
    r = !a;
    if (a != b && !(r == 0)) return 1;
    return 0;
}
"""
        result = analyze_source(src, "logic.c")
        self.assertEqual(result.logical_operators, 5)
        self.assertEqual(result.functions[0].ccn, 5)
        self.assertEqual(result.conditional_statements, 1)

    def test_unary_pointer_uses_after_keywords(self):
        src = """int f(int *p) {
    if (*p) return *p;
    throw *p;
}
"""
        result = analyze_source(src, "unary.c")
        # declaration *p, if (*p), return *p, throw *p
        self.assertEqual(result.pointer_operations, 4)

    def test_disable_markers_only_in_comments(self):
        src = """int first(void) { return 1; }
// XLIZARD_DISABLE
int ignored(void) { if (1) return 2; return 0; }
/* XLIZARD_ENABLE */
int last(void) { return 3; }
"""
        result = analyze_source(src, "disable.c")
        self.assertEqual([f.disabled for f in result.functions], [False, True, False])
        self.assertEqual(result.active_function_count, 2)
        self.assertEqual(result.disabled_function_count, 1)
        self.assertEqual(result.max_cyclomatic_complexity, 1)

    def test_string_marker_does_not_disable(self):
        src = 'const char *s = "XLIZARD_DISABLE";\nint f(void) { return 0; }\n'
        result = analyze_source(src, "strings.c")
        self.assertFalse(result.functions[0].disabled)

    def test_preprocessor_branches_inside_body_affect_ccn(self):
        src = """int branchy(int x) {
#if defined(A)
    if (x) return 1;
#elif defined(B)
    if (x) return 2;
#endif
    return 0;
}
"""
        result = analyze_source(src, "pp.c")
        self.assertEqual(result.functions[0].ccn, 5)
        self.assertEqual(result.conditional_statements, 2)
        self.assertEqual(result.preprocessor_directives, 3)

    def test_header_guard_directives_do_not_change_function_ccn(self):
        src = """#ifndef DEMO_H
#define DEMO_H
#ifdef EXTRA
int f(void) { return 0; }
#endif
#endif
"""
        result = analyze_source(src, "demo.h", language="cpp")
        self.assertEqual(result.functions[0].ccn, 1)
        self.assertEqual(result.preprocessor_directives, 5)

    def test_malformed_input_reports_diagnostics_without_raising(self):
        for src in ("int broken(void) { return 0;", "int f(void) { return 0; } }", "/* open", "int f(void) { '''"):
            result = analyze_source(src, "broken.c")
            self.assertIsInstance(result.diagnostics, tuple)
        self.assertTrue(analyze_source("int broken(void) { return 0;", "broken.c").diagnostics)


class CppTests(unittest.TestCase):
    def test_namespaces_classes_constructors_operators(self):
        src = """namespace demo {
class Widget {
public:
    Widget(int x) : value_(x), items_{1, 2} {}
    ~Widget() {}
    int get() const noexcept { return value_; }
    int operator()(int a) const { return a + value_; }
    bool operator<(const Widget& other) const { return value_ < other.value_; }
    bool operator&&(const Widget& other) const { return value_ && other.value_; }
private:
    int value_;
    std::vector<int> items_;
};
template <typename T>
T maxOf(T a, T b) { return a > b ? a : b; }
}
"""
        result = analyze_source(src, "widgets.cpp")
        functions = by_name(result)
        self.assertEqual(list(functions), [
            "demo::Widget::Widget", "demo::Widget::~Widget", "demo::Widget::get",
            "demo::Widget::operator()", "demo::Widget::operator <",
            "demo::Widget::operator &&", "demo::maxOf",
        ])
        self.assertEqual(functions["demo::Widget::Widget"].parameter_count, 1)
        self.assertEqual(functions["demo::Widget::Widget"].max_block_depth, 0)
        self.assertEqual(functions["demo::Widget::get"].parameter_count, 0)
        self.assertEqual(functions["demo::Widget::operator()"].parameter_count, 1)
        self.assertEqual(functions["demo::Widget::operator &&"].ccn, 2)
        self.assertEqual(functions["demo::maxOf"].ccn, 2)
        self.assertEqual(result.logical_operators, 1)  # only the expression in operator&&
        self.assertEqual(result.pointer_operations, 0)

    def test_rvalue_references_are_not_logical_operators_or_ccn(self):
        src = """struct Item {};
int forwarding(Item&& item, bool ready, bool running) {
    Item&& local = static_cast<Item&&>(item);
    if (ready && running) { return 1; }
    return ready || !running;
}
"""
        result = analyze_source(src, "refs.cpp")
        function = result.functions[0]
        self.assertEqual(function.parameter_count, 3)
        self.assertEqual(function.ccn, 4)
        self.assertEqual(result.logical_operators, 3)
        self.assertEqual(result.conditional_statements, 1)

    def test_qualified_types_in_rvalue_references_and_pointer_declarations(self):
        src = """void sink(int&& x);
int use_qualified() {
    std::string&& text = std::string("x");
    std::string *title = 0;
    int count = 0;
    if (text.size() && count == 0) { return 1; }
    return 0;
}
"""
        result = analyze_source(src, "qualified.cpp")
        use = by_name(result)["use_qualified"]
        self.assertEqual(use.ccn, 3)          # base + if + logical &&
        self.assertEqual(result.logical_operators, 1)
        self.assertEqual(result.pointer_operations, 1)
        self.assertEqual([function.name for function in result.functions], ["use_qualified"])

    def test_using_namespace_std_lowercase_types_are_recognized(self):
        src = """using namespace std;
int measure() {
    string *label = 0;
    string&& temporary = string("x");
    bool ok = true && label != 0;
    return ok ? 1 : 0;
}
"""
        result = analyze_source(src, "std_types.cpp")
        function = result.functions[0]
        self.assertEqual(function.parameter_count, 0)
        self.assertEqual(function.ccn, 3)       # base + logical && + ternary
        self.assertEqual(result.pointer_operations, 1)
        self.assertEqual(result.logical_operators, 1)

    def test_template_parameters_with_commas(self):
        src = """template <typename K, typename V>
int merge(const std::map<K, V>& left, int (&callback)(K, V), V right = V{}) {
    return 0;
}
"""
        result = analyze_source(src, "merge.cpp")
        self.assertEqual(len(result.functions), 1)
        function = result.functions[0]
        self.assertEqual(function.name, "merge")
        self.assertEqual(function.parameter_count, 3)
        self.assertEqual(function.ccn, 1)

    def test_raw_strings_char_literals_and_comments_are_opaque(self):
        src = """int raw(void) {
    const char* s = R"x({ if (a && b) { } // } )x";
    char c = '}';
    // if (x) { && }
    return 0;
}
"""
        result = analyze_source(src, "raw.cpp")
        function = result.functions[0]
        self.assertEqual(function.ccn, 1)
        self.assertEqual(function.max_block_depth, 0)
        self.assertEqual(result.logical_operators, 0)
        self.assertEqual(result.pointer_operations, 1)
        self.assertEqual(result.total_lines, 6)
        self.assertEqual(result.comment_lines, 1)

    def test_trailing_return_attributes_noexcept(self):
        src = "[[nodiscard]] inline auto compute(int x) noexcept -> decltype(x + 1) { return x ? 1 : 0; }\n"
        result = analyze_source(src, "trailing.cpp")
        self.assertEqual([f.name for f in result.functions], ["compute"])
        function = result.functions[0]
        self.assertEqual(function.ccn, 2)
        self.assertEqual(function.parameter_count, 1)

    def test_lambdas_belong_to_enclosing_function(self):
        src = """int lambdas(int x) {
    auto f = [&](int y) { return y > 0 ? y : 0; };
    auto g = [&]() -> int { if (x) return 1; return 0; };
    return f(x) + g();
}
"""
        result = analyze_source(src, "lambdas.cpp")
        self.assertEqual([f.name for f in result.functions], ["lambdas"])
        self.assertEqual(result.functions[0].ccn, 3)
        self.assertEqual(result.functions[0].max_block_depth, 1)
        self.assertEqual(result.pointer_operations, 0)
        self.assertEqual(result.logical_operators, 0)

    def test_try_catch_adds_complexity(self):
        src = """int guarded(int x) {
    try { if (x) throw x; }
    catch (int) { return 1; }
    catch (...) { return 2; }
    return 0;
}
"""
        result = analyze_source(src, "guarded.cpp")
        self.assertEqual(result.functions[0].ccn, 4)
        self.assertEqual(result.conditional_statements, 3)
        self.assertEqual(result.functions[0].max_block_depth, 1)

    def test_extern_c_and_nested_namespaces(self):
        src = """extern "C" {
int c_api(void) { return 0; }
}
namespace outer::inner {
void nested() {}
}
"""
        result = analyze_source(src, "nested.cpp")
        self.assertEqual([f.name for f in result.functions], ["c_api", "outer::inner::nested"])

    def test_alternative_operator_keywords_in_cpp(self):
        src = "bool both(bool a, bool b, bool c) { if (a and b or c) { return not a; } return false; }\n"
        result = analyze_source(src, "alt.cpp")
        self.assertEqual(result.functions[0].ccn, 4)
        self.assertEqual(result.logical_operators, 3)

    def test_alternative_keywords_are_identifiers_in_c(self):
        src = "int f(int a, int b, int c) { int and = a; return and + b; }\n"
        result = analyze_source(src, "alt.c")
        self.assertEqual(result.functions[0].ccn, 1)
        self.assertEqual(result.logical_operators, 0)


if __name__ == "__main__":
    unittest.main()
