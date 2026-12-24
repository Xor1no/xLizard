"""C/C++ lexical scanner used by the analyzer and by all metric calculations.

The scanner never executes or imports the source it reads. It recognizes
comments, literals, preprocessing directives and operators, and records which
physical lines contain code and/or comments.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Token:
    kind: str          # ident, number, string, char, op, directive
    value: str
    line: int
    end_line: int


@dataclass(frozen=True, slots=True)
class Comment:
    value: str
    start_line: int
    end_line: int


@dataclass(frozen=True, slots=True)
class Directive:
    name: str
    line: int
    end_line: int


@dataclass(frozen=True, slots=True)
class LexedSource:
    tokens: tuple[Token, ...]
    comments: tuple[Comment, ...]
    directives: tuple[Directive, ...]
    total_lines: int
    code_lines: frozenset[int]
    comment_lines: frozenset[int]
    diagnostics: tuple[str, ...]

    @property
    def pure_comment_lines(self) -> frozenset[int]:
        return self.comment_lines - self.code_lines

    @property
    def mixed_lines(self) -> frozenset[int]:
        return self.comment_lines & self.code_lines

    @property
    def blank_line_count(self) -> int:
        return self.total_lines - len(self.code_lines | self.comment_lines)


_OPERATORS = sorted(
    (
        ">>=", "<<=", "<=>", "->*", "...", "%:%:", "##",
        "::", "->", ".*", "++", "--", "<<", ">>", "<=", ">=", "==", "!=",
        "&&", "||", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
        "<:", ":>", "<%", "%>", "%:",
        "{", "}", "[", "]", "(", ")", ";", ":", "?", ".", "~", "!", "+",
        "-", "*", "/", "%", "^", "&", "|", "=", "<", ">", ",", "#",
    ),
    key=len,
    reverse=True,
)
_DIGRAPHS = {"<:": "[", ":>": "]", "<%": "{", "%>": "}", "%:": "#"}
_STRING_PREFIXES = ("u8", "u", "U", "L")


def _directive_name(raw: str, prefix_length: int) -> str:
    i, n = prefix_length, len(raw)
    while i < n:
        ch = raw[i]
        if ch in " \t\v\f\r":
            i += 1
            continue
        if raw.startswith("/*", i):
            end = raw.find("*/", i + 2)
            if end == -1:
                return ""
            i = end + 2
            continue
        if raw.startswith("//", i):
            return ""
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (raw[j].isalnum() or raw[j] == "_"):
                j += 1
            return raw[i:j]
        return ""
    return ""


def _total_lines(source: str) -> int:
    if not source:
        return 0
    lines = source.count("\n") + 1
    if source.endswith("\n"):
        lines -= 1
    return lines


class _Scanner:
    def __init__(self, source: str) -> None:
        self.source = source
        self.length = len(source)
        self.index = 0
        self.line = 1
        self.code_on_line = False
        self.tokens: list[Token] = []
        self.comments: list[Comment] = []
        self.directives: list[Directive] = []
        self.code_lines: set[int] = set()
        self.comment_lines: set[int] = set()
        self.diagnostics: list[str] = []

    def _mark(self, target: set[int], start: int, end: int | None = None) -> None:
        target.update(range(start, (self.line if end is None else end) + 1))

    def _newline(self) -> None:
        self.line += 1
        self.code_on_line = False

    def _splice(self) -> None:
        """Consume backslash-newline inside an already started token."""
        self.index += 2
        self.line += 1

    def _try_literal(self) -> tuple[str, int] | None:
        s, i, n = self.source, self.index, self.length
        j = i
        for prefix in _STRING_PREFIXES:
            if s.startswith(prefix, i):
                j = i + len(prefix)
                break
        if s.startswith('R"', j):
            return "raw", j + 2
        if j < n and s[j] in "\"'":
            return ("string" if s[j] == '"' else "char"), j
        if i < n and s[i] in "\"'":
            return ("string" if s[i] == '"' else "char"), i
        return None

    def _scan_literal(self, kind: str, quote_index: int) -> None:
        s, n = self.source, self.length
        start_line, start_index = self.line, self.index
        if kind == "raw":
            opening = s.find("(", quote_index)
            if opening == -1 or opening - quote_index > 16 or "\n" in s[quote_index:opening]:
                self.diagnostics.append(f"malformed raw string literal at line {start_line}")
                self.index = quote_index
                self._scan_quoted('"', "string", start_line, start_index)
                return
            delimiter = s[quote_index:opening]
            if any(c in ' ()\\\t\v\f\r\n' for c in delimiter):
                self.diagnostics.append(f"malformed raw string delimiter at line {start_line}")
            closing = ")" + delimiter + '"'
            end = s.find(closing, opening + 1)
            if end == -1:
                self.diagnostics.append(f"unterminated raw string literal at line {start_line}")
                end_pos = n
            else:
                end_pos = end + len(closing)
            segment = s[start_index:end_pos]
            for _ in range(segment.count("\n")):
                self.line += 1
            self.index = end_pos
            self._mark(self.code_lines, start_line)
            self.tokens.append(Token("string", segment, start_line, self.line))
            self.code_on_line = True
            return
        quote = s[quote_index]
        self._scan_quoted(quote, kind, start_line, start_index, quote_index)

    def _scan_quoted(self, quote: str, kind: str, start_line: int,
                     start_index: int, quote_index: int | None = None) -> None:
        s, n = self.source, self.length
        j = (quote_index if quote_index is not None else start_index) + 1
        closed = False
        while j < n:
            ch = s[j]
            if ch == "\\":
                if j + 1 < n and s[j + 1] == "\n":
                    j += 2
                    self.line += 1
                    continue
                if j + 1 < n and s[j + 1] == "\r" and j + 2 < n and s[j + 2] == "\n":
                    j += 3
                    self.line += 1
                    continue
                j += 2
                continue
            if ch == quote:
                j += 1
                closed = True
                break
            if ch == "\n":
                break
            j += 1
        if not closed:
            self.diagnostics.append(f"unterminated literal at line {start_line}")
        self.index = j
        self._mark(self.code_lines, start_line)
        self.tokens.append(Token(kind, s[start_index:j], start_line, self.line))
        self.code_on_line = True

    def _scan_block_comment(self) -> None:
        s, n = self.source, self.length
        start_index, start_line = self.index, self.line
        j = self.index + 2
        closed = False
        while j < n:
            if s[j] == "*" and j + 1 < n and s[j + 1] == "/":
                j += 2
                closed = True
                break
            if s[j] == "\n":
                self.line += 1
                self.code_on_line = False
            j += 1
        if not closed:
            self.diagnostics.append(f"unterminated block comment at line {start_line}")
        self.index = j
        self._mark(self.comment_lines, start_line)
        self.comments.append(Comment(s[start_index:j], start_line, self.line))

    def _scan_line_comment(self) -> None:
        s, n = self.source, self.length
        start_index, start_line = self.index, self.line
        j = self.index + 2
        while j < n:
            ch = s[j]
            if ch == "\\" and j + 1 < n and s[j + 1] == "\n":
                j += 2
                self.line += 1
                self.code_on_line = False
                continue
            if ch == "\\" and j + 2 < n and s[j + 1] == "\r" and s[j + 2] == "\n":
                j += 3
                self.line += 1
                self.code_on_line = False
                continue
            if ch == "\n":
                break
            j += 1
        self.index = j
        self._mark(self.comment_lines, start_line)
        self.comments.append(Comment(s[start_index:j], start_line, self.line))

    def _scan_directive(self) -> None:
        s, n = self.source, self.length
        start_index, start_line = self.index, self.line
        prefix_length = 2 if s.startswith("%:", start_index) else 1
        j = start_index + prefix_length
        while j < n:
            ch = s[j]
            if ch == "\\" and j + 1 < n and s[j + 1] == "\n":
                j += 2
                self.line += 1
                continue
            if ch == "\\" and j + 2 < n and s[j + 1] == "\r" and s[j + 2] == "\n":
                j += 3
                self.line += 1
                continue
            if ch == "\n":
                break
            if ch == "/" and j + 1 < n and s[j + 1] == "*":
                comment_start, comment_line = j, self.line
                end = s.find("*/", j + 2)
                segment_end = n if end == -1 else end + 2
                if end == -1:
                    self.diagnostics.append(f"unterminated block comment at line {comment_line}")
                self.line += s.count("\n", j, segment_end)
                self._mark(self.comment_lines, comment_line)
                self.comments.append(Comment(s[comment_start:segment_end], comment_line, self.line))
                j = segment_end
                continue
            if ch == "/" and j + 1 < n and s[j + 1] == "/":
                comment_start, comment_line = j, self.line
                j += 2
                while j < n and s[j] != "\n":
                    if s[j] == "\\" and j + 1 < n and s[j + 1] == "\n":
                        j += 2
                        self.line += 1
                        continue
                    j += 1
                self._mark(self.comment_lines, comment_line)
                self.comments.append(Comment(s[comment_start:j], comment_line, self.line))
                break
            if ch in "\"'":
                quote = ch
                j += 1
                while j < n and s[j] != "\n":
                    if s[j] == "\\" and j + 1 < n:
                        if s[j + 1] == "\n":
                            self.line += 1
                        j += 2
                        continue
                    if s[j] == quote:
                        j += 1
                        break
                    j += 1
                continue
            j += 1
        raw = s[start_index:j]
        name = _directive_name(raw, prefix_length)
        self.index = j
        self._mark(self.code_lines, start_line)
        self.code_on_line = True
        self.directives.append(Directive(name, start_line, self.line))
        self.tokens.append(Token("directive", name, start_line, self.line))

    def run(self) -> LexedSource:
        s, n = self.source, self.length
        while self.index < n:
            i = self.index
            ch = s[i]
            if ch == "\n":
                self.index += 1
                self._newline()
                continue
            if ch in " \t\r\f\v\x00":
                self.index += 1
                continue
            if ch == "\\" and i + 1 < n and s[i + 1] == "\n":
                self.index += 2
                self.line += 1
                continue
            if ch == "/" and i + 1 < n and s[i + 1] == "/":
                self._scan_line_comment()
                continue
            if ch == "/" and i + 1 < n and s[i + 1] == "*":
                self._scan_block_comment()
                continue
            if not self.code_on_line and (ch == "#" or s.startswith("%:", i)):
                self._scan_directive()
                continue
            literal = self._try_literal()
            if literal is not None:
                kind, quote_index = literal
                self._scan_literal(kind, quote_index)
                continue
            if ch.isdigit() or (ch == "." and i + 1 < n and s[i + 1].isdigit()):
                token_line = self.line
                j = i + 1
                while j < n:
                    c = s[j]
                    if c == "\\" and j + 1 < n and s[j + 1] == "\n":
                        j += 2
                        self.line += 1
                    elif c.isalnum() or c in "_'.":
                        j += 1
                    elif c in "+-" and j > i and s[j - 1] in "eEpP":
                        j += 1
                    else:
                        break
                self.index = j
                self._mark(self.code_lines, token_line)
                self.tokens.append(Token("number", s[i:j].replace("\\\n", ""), token_line, self.line))
                self.code_on_line = True
                continue
            if ch.isalpha() or ch in "_$" or ord(ch) >= 128:
                token_line = self.line
                j = i + 1
                while j < n:
                    c = s[j]
                    if c.isalnum() or c in "_$" or ord(c) >= 128:
                        j += 1
                    elif c == "\\" and j + 1 < n and s[j + 1] == "\n":
                        j += 2
                        self.line += 1
                    elif c == "\\" and j + 1 < n and s[j + 1] in "uU":
                        j += 2
                    else:
                        break
                self.index = j
                self._mark(self.code_lines, token_line)
                self.tokens.append(Token("ident", s[i:j].replace("\\\n", ""), token_line, self.line))
                self.code_on_line = True
                continue
            matched = None
            for operator in _OPERATORS:
                if s.startswith(operator, i):
                    matched = operator
                    break
            if matched is None:
                self.diagnostics.append(f"unexpected character at line {self.line}")
                self.index += 1
                continue
            self.index = i + len(matched)
            self._mark(self.code_lines, self.line)
            self.tokens.append(Token("op", _DIGRAPHS.get(matched, matched), self.line, self.line))
            self.code_on_line = True
        return LexedSource(
            tokens=tuple(self.tokens),
            comments=tuple(self.comments),
            directives=tuple(self.directives),
            total_lines=_total_lines(s),
            code_lines=frozenset(self.code_lines),
            comment_lines=frozenset(self.comment_lines),
            diagnostics=tuple(self.diagnostics),
        )


def lex(source: str) -> LexedSource:
    """Tokenize C/C++ source text (newlines are normalized to LF)."""
    if not isinstance(source, str):
        raise TypeError("source must be str")
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    return _Scanner(source).run()
