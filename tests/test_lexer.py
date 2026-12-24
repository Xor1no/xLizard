import unittest

from xlizard.lexer import lex


def values(source):
    return [token.value for token in lex(source).tokens]


class LexerTests(unittest.TestCase):
    def test_operators_and_identifiers(self):
        self.assertEqual(
            values("int main(void) { x >>= 2; y = a->b + c::d; }"),
            ["int", "main", "(", "void", ")", "{", "x", ">>=", "2", ";",
             "y", "=", "a", "->", "b", "+", "c", "::", "d", ";", "}"],
        )

    def test_line_and_block_comments_are_not_tokens(self):
        source = "int a; // c\n/* block\nstill */ int b;\n"
        result = lex(source)
        self.assertEqual([t.value for t in result.tokens], ["int", "a", ";", "int", "b", ";"])
        self.assertEqual(result.total_lines, 3)
        self.assertEqual(result.code_lines, frozenset({1, 3}))
        self.assertEqual(result.comment_lines, frozenset({1, 2, 3}))
        self.assertEqual(result.pure_comment_lines, frozenset({2}))
        self.assertEqual(result.blank_line_count, 0)

    def test_literals_do_not_leak_comment_markers_or_braces(self):
        source = (
            'const char *s = "http://x /* y */ {";\n'
            "char c = '}';\n"
            'auto raw = R"tag(a " b // c { } )"tag";\n'
        )
        result = lex(source)
        self.assertEqual(result.comment_lines, frozenset())
        self.assertFalse(any(t.value in "{}" for t in result.tokens if t.kind == "op"))
        self.assertEqual(sum(t.kind == "string" for t in result.tokens), 2)
        self.assertEqual([t.value for t in result.tokens if t.kind == "char"], ["'}'"])

    def test_raw_string_spans_lines(self):
        source = 'auto s = R"x(first\nsecond)x";\nint x;\n'
        result = lex(source)
        self.assertEqual(result.total_lines, 3)
        self.assertEqual(result.code_lines, frozenset({1, 2, 3}))
        strings = [t for t in result.tokens if t.kind == "string"]
        self.assertEqual(len(strings), 1)
        self.assertEqual(strings[0].line, 1)
        self.assertEqual(strings[0].end_line, 2)

    def test_escaped_quote_and_continuation(self):
        source = '"a \\" // b";\n"line \\\ncontinued";\nint z;\n'
        result = lex(source)
        self.assertEqual(result.comment_lines, frozenset())
        self.assertEqual(result.total_lines, 4)
        self.assertEqual(result.code_lines, frozenset({1, 2, 3, 4}))

    def test_digit_separators_and_floats(self):
        self.assertEqual(values("1'000 + 0xFF'FF + 1.5e-3"),
                         ["1'000", "+", "0xFF'FF", "+", "1.5e-3"])

    def test_preprocessor_directive_with_continuation_is_one_token(self):
        source = "#define M(x) \\\n  ((x) + \\\n   1)\nint x = M(2);\n"
        result = lex(source)
        directives = [t for t in result.tokens if t.kind == "directive"]
        self.assertEqual([(t.value, t.line, t.end_line) for t in directives], [("define", 1, 3)])
        self.assertEqual(result.directives[0].name, "define")
        self.assertEqual(result.code_lines, frozenset({1, 2, 3, 4}))
        self.assertEqual(values("int x = M(2);\n"), ["int", "x", "=", "M", "(", "2", ")", ";"])

    def test_hash_after_code_is_an_operator(self):
        result = lex("x = a # b;\n#include <x>\n")
        self.assertEqual([t.kind for t in result.tokens].count("directive"), 1)
        self.assertIn("#", [t.value for t in result.tokens])

    def test_unterminated_inputs_do_not_raise(self):
        self.assertTrue(lex("int x = 'a").diagnostics)
        self.assertTrue(lex('const char *s = "abc').diagnostics)
        self.assertTrue(lex("/* never closed").diagnostics)
        self.assertTrue(lex('auto s = R"tag(abc').diagnostics)

    def test_line_splice_outside_token(self):
        result = lex("int a = 1 + \\\n2;\n")
        self.assertEqual(result.total_lines, 2)
        self.assertEqual(result.code_lines, frozenset({1, 2}))
        self.assertEqual(values("int a = 1 + \\\n2;\n"), ["int", "a", "=", "1", "+", "2", ";"])

    def test_comments_before_directive(self):
        result = lex("/* leading */ #define X 1\nint a;\n")
        self.assertEqual([t.kind for t in result.tokens if t.kind == "directive"], ["directive"])
        self.assertEqual(result.comment_lines, frozenset({1}))

    def test_blank_physical_lines(self):
        self.assertEqual(lex("").total_lines, 0)
        self.assertEqual(lex("\n").total_lines, 1)
        self.assertEqual(lex("int x;\n").total_lines, 1)
        self.assertEqual(lex("int x;\n\n").total_lines, 2)
        self.assertEqual(lex("int x;").total_lines, 1)

    def test_non_ascii_identifier(self):
        self.assertEqual(values("int функция(void) { return 1; }"),
                         ["int", "функция", "(", "void", ")", "{", "return", "1", ";", "}"])


if __name__ == "__main__":
    unittest.main()
