"""Structural and metric analysis for C and C++ translation units.

This is a tolerant declaration scanner for metrics, not a compiler front end.
It recognizes function definitions from tokens, then computes all metrics from
the same token stream and the line map produced by :mod:`xlizard.lexer`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .lexer import LexedSource, Token, lex
from .models import FileInfo, FunctionInfo

CPP_SUFFIXES = {".cpp", ".cc", ".cxx", ".c++", ".hpp", ".hh", ".hxx", ".h++", ".inl", ".ipp", ".tpp"}
C_SUFFIXES = {".c", ".h"}

_TYPE_WORDS = frozenset({
    "auto", "bool", "char", "char8_t", "char16_t", "char32_t", "double", "float",
    "int", "long", "short", "signed", "unsigned", "void", "wchar_t", "_Bool",
    "_Complex", "_Imaginary", "const", "volatile", "restrict", "static", "extern",
    "register", "inline", "constexpr", "consteval", "constinit", "mutable",
    "thread_local", "typedef", "using", "typename", "struct", "class", "union",
    "enum", "decltype", "size_t", "ssize_t", "ptrdiff_t", "uint8_t", "uint16_t",
    "uint32_t", "uint64_t", "int8_t", "int16_t", "int32_t", "int64_t", "intptr_t",
    "uintptr_t", "FILE", "HANDLE", "BOOL", "DWORD", "LPVOID", "LPCSTR",
    # Common standard-library type names visible after using-declarations.
    # This keeps pointer/rvalue classification useful without a compiler front end.
    "string", "wstring", "string_view", "vector", "map", "unordered_map",
    "set", "unordered_set", "multimap", "multiset", "list", "deque", "array",
    "pair", "tuple", "optional", "variant", "unique_ptr", "shared_ptr",
    "weak_ptr", "function", "thread", "mutex", "span",
})
_CCN_KEYWORDS = frozenset({"if", "for", "while", "case", "catch"})
_CCN_DIRECTIVES = frozenset({"if", "ifdef", "ifndef", "elif"})
_CONDITIONAL_KEYWORDS = frozenset({"if", "else", "switch", "for", "while", "do", "catch"})
_EXPRESSION_KEYWORDS = frozenset({
    "return", "throw", "case", "delete", "new", "co_return", "co_yield", "co_await",
    "sizeof", "alignof", "_Alignof", "typeid", "else", "do", "static_assert",
})
_CONTROL_PAREN_KEYWORDS = frozenset({"if", "while", "for", "switch", "catch", "sizeof", "alignof", "decltype", "typeof", "__typeof__", "noexcept", "static_assert"})
_ACCESS_LABELS = frozenset({"public", "protected", "private", "slots", "signals", "Q_SIGNALS", "Q_SLOTS"})
_NOT_NAME_KEYWORDS = frozenset({
    "if", "else", "for", "while", "switch", "case", "default", "return", "goto",
    "break", "continue", "typedef", "using", "namespace", "template", "class",
    "struct", "union", "enum", "sizeof", "alignof", "decltype", "true", "false",
    "nullptr", "new", "delete", "this", "operator",
} | _TYPE_WORDS)
_SKIP_PREFIX_CALLS = frozenset({
    "__attribute__", "__attribute", "__declspec", "alignas", "_Alignas", "decltype",
    "typeof", "__typeof__", "__typeof", "noexcept", "requires", "enable_if_t",
    "_Atomic", "_BitInt",
})
_ALLOWED_CAST_WORDS = _TYPE_WORDS | {"const_cast", "static_cast", "dynamic_cast", "reinterpret_cast"}
_CAST_FORBIDDEN_OWNERS = frozenset({"sizeof", "alignof", "_Alignof", "noexcept", "typeid", "decltype", "typeof", "__typeof__", "static_assert"})
@dataclass(slots=True)
class _FunctionSpan:
    name: str
    long_name: str
    start_index: int
    body_open: int
    end_index: int
    param_open: int
    param_close: int
    parameters: tuple[str, ...]


def _pairs(tokens: list[Token]) -> tuple[dict[int, int], dict[int, int]]:
    opens: dict[str, str] = {"(": ")", "[": "]", "{": "}"}
    stacks: dict[str, list[int]] = {v: [] for v in opens.values()}
    forward: dict[int, int] = {}
    backward: dict[int, int] = {}
    for index, token in enumerate(tokens):
        value = token.value
        if token.kind != "op":
            continue
        if value in opens:
            stacks[opens[value]].append(index)
        elif value in stacks:
            stack = stacks[value]
            if stack:
                opener = stack.pop()
                forward[opener] = index
                backward[index] = opener
    return forward, backward


def _skip_angles(tokens: list[Token], start: int, limit: int) -> int | None:
    """Return the index just after a balanced <...> group starting at start."""
    if start >= limit or tokens[start].value != "<":
        return None
    depth = 0
    i = start
    while i < limit:
        value = tokens[i].value
        if value == "<":
            depth += 1
        elif value == ">":
            depth -= 1
        elif value == ">>":
            depth -= 2
        elif value in (";", "{", "}"):
            return None
        if depth <= 0:
            return i + 1 if depth == 0 else None
        i += 1
    return None


def _find_param_open(tokens: list[Token], forward: dict[int, int],
                     boundary: int, limit: int) -> int | None:
    i = boundary
    # Multiple leading template<...> clauses (including explicit instantiations).
    while i < limit and tokens[i].value == "template" and i + 1 < limit and tokens[i + 1].value == "<":
        after = _skip_angles(tokens, i + 1, limit)
        if after is None:
            break
        i = after
    while i < limit:
        token = tokens[i]
        value = token.value
        if value in (";", "{", "}"):
            return None
        if value == "<" and i > boundary:
            previous = tokens[i - 1]
            if previous.value != "operator" and (previous.kind == "ident" or previous.value in (">", ">>")):
                after_angles = _skip_angles(tokens, i, limit)
                if after_angles is not None:
                    i = after_angles
                    continue
        if value == "[":
            close = forward.get(i)
            if close is None or close >= limit:
                return None
            i = close + 1
            continue
        if value == "(":
            if i > boundary and tokens[i - 1].value == "operator":
                close = forward.get(i)
                if close is None or close >= limit:
                    return None
                i = close + 1
                continue
            if i > boundary and tokens[i - 1].kind == "ident" and tokens[i - 1].value in _SKIP_PREFIX_CALLS:
                close = forward.get(i)
                if close is None or close >= limit:
                    return None
                i = close + 1
                continue
            return i
        i += 1
    return None


def _template_name_start(tokens: list[Token], close_index: int, boundary: int) -> int | None:
    depth = 0
    j = close_index
    while j >= boundary:
        value = tokens[j].value
        if value == ">":
            depth += 1
        elif value == ">>":
            depth += 2
        elif value == "<":
            depth -= 1
            if depth == 0:
                return j - 1 if j - 1 >= boundary and tokens[j - 1].kind == "ident" else None
        elif value in (";", "{", "}"):
            return None
        j -= 1
    return None


def _qualified_start(tokens: list[Token], start: int, boundary: int) -> int:
    if start - 1 >= boundary and tokens[start - 1].value == "~":
        start -= 1
    while start - 1 >= boundary and tokens[start - 1].value == "::":
        close = start - 2
        if close < boundary:
            break
        if tokens[close].value == ">":
            found = _template_name_start(tokens, close, boundary)
            if found is None:
                break
            comp_start = found
        elif tokens[close].kind == "ident":
            comp_start = close
        else:
            break
        if comp_start - 1 >= boundary and tokens[comp_start - 1].value == "~":
            comp_start -= 1
        start = comp_start
    # A leading global qualifier ::foo is part of the displayed name only when
    # it is explicitly present in the definition.
    if start - 1 >= boundary and tokens[start - 1].value == "::":
        start -= 1
    return start


def _format_operator(tokens: list[Token], op_index: int, param_open: int) -> str:
    parts = [tokens[k].value for k in range(op_index + 1, param_open)]
    if parts == ["(", ")"]:
        spelling = "()"
    elif parts and parts[0] in ("(", "[") and len(parts) >= 2:
        spelling = "".join(parts)
    elif parts and all(p.isalpha() or p == "_" for p in parts):
        spelling = " ".join(parts)
    elif parts:
        spelling = "".join(parts)
    else:
        spelling = ""
    return "operator" + ("" if spelling.startswith("(") or spelling.startswith("[") else " ") + spelling


def _extract_name(tokens: list[Token], boundary: int, param_open: int) -> tuple[str, int] | None:
    if param_open <= boundary:
        return None
    prefix = tokens[boundary:param_open]
    op_index = None
    angle = 0
    for offset, token in enumerate(prefix):
        value = token.value
        if value == "<":
            angle += 1
        elif value == ">":
            angle = max(0, angle - 1)
        elif value == ">>":
            angle = max(0, angle - 2)
        elif token.kind == "ident" and value == "operator" and angle == 0:
            op_index = boundary + offset
    if op_index is not None:
        qualifier_start = op_index
        if op_index - 1 >= boundary and tokens[op_index - 1].value == "::":
            component = op_index - 2
            if component >= boundary and tokens[component].kind == "ident":
                qualifier_start = _qualified_start(tokens, component, boundary)
            elif component >= boundary and tokens[component].value == ">":
                found = _template_name_start(tokens, component, boundary)
                qualifier_start = (_qualified_start(tokens, found, boundary)
                                   if found is not None else op_index - 1)
            else:
                qualifier_start = op_index - 1
        spelling = _format_operator(tokens, op_index, param_open)
        name = "".join(t.value for t in tokens[qualifier_start:op_index]) + spelling
        return name, qualifier_start
    last = param_open - 1
    token = tokens[last]
    if token.kind == "ident":
        name_start = _qualified_start(tokens, last, boundary)
    elif token.value == ">":
        found = _template_name_start(tokens, last, boundary)
        if found is None:
            return None
        name_start = _qualified_start(tokens, found, boundary)
    else:
        return None
    name = "".join(t.value for t in tokens[name_start:param_open])
    if not name or tokens[name_start].value in _NOT_NAME_KEYWORDS and tokens[name_start].value not in ("~",):
        if tokens[name_start].value != "~" and tokens[name_start].kind == "ident" and tokens[name_start].value in _NOT_NAME_KEYWORDS:
            return None
    return name, name_start


def _prefix_is_declaration(tokens: list[Token], boundary: int, name_start: int) -> bool:
    """Reject obvious expressions such as ``x = foo(...) {``."""
    angle = 0
    square = 0
    for token in tokens[boundary:name_start]:
        value = token.value
        if value == "[": square += 1
        elif value == "]": square = max(0, square - 1)
        if square:
            continue
        if value == "<": angle += 1
        elif value == ">": angle = max(0, angle - 1)
        elif value == ">>": angle = max(0, angle - 2)
        if angle:
            continue
        if value in ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "==", "!=", "&&", "||"):
            return False
        if token.kind == "ident" and value in ("return", "throw", "if", "while", "for", "switch", "case", "sizeof", "alignof"):
            return False
        if value in (";", "{", "}", "?", "++", "--", "+", "-", "/", "%", "|", "^", "!"):
            return False
    return True


def _looks_like_template_open(tokens: list[Token], index: int, end: int) -> bool:
    """A '<' after a name is a template argument list only if a closing '>' follows."""
    depth = 0
    angle = 1
    for k in range(index + 1, end):
        token = tokens[k]
        value = token.value
        if value in ("(", "[", "{"):
            depth += 1
        elif value in (")", "]", "}"):
            if depth:
                depth -= 1
            else:
                return False
        elif depth == 0:
            if value == "<":
                angle += 1
            elif value == ">":
                angle -= 1
                if angle == 0:
                    return True
            elif value == ">>":
                angle -= 2
                if angle <= 0:
                    return True
            if value in (";", "=", "?"):
                return False
            if token.kind == "ident" and value in ("return", "if", "for", "while", "case"):
                return False
    return False


def _split_top_level(tokens: list[Token], start: int, end: int) -> list[tuple[int, int]]:
    parts: list[tuple[int, int]] = []
    part_start = start
    paren = bracket = brace = angle = 0
    previous: Token | None = None
    for index in range(start, end):
        token = tokens[index]
        value = token.value
        if token.kind == "op":
            if value == "(": paren += 1
            elif value == ")": paren = max(0, paren - 1)
            elif value == "[": bracket += 1
            elif value == "]": bracket = max(0, bracket - 1)
            elif value == "{": brace += 1
            elif value == "}": brace = max(0, brace - 1)
            elif value == "<" and previous is not None and (previous.kind == "ident" or previous.value in (">", ">>")) and angle == 0:
                if _looks_like_template_open(tokens, index, end):
                    angle = 1
            elif value == "<" and angle:
                angle += 1
            elif value == ">" and angle:
                angle -= 1
            elif value == ">>" and angle:
                angle = max(0, angle - 2)
            elif value == "," and paren == bracket == brace == angle == 0:
                parts.append((part_start, index))
                part_start = index + 1
        previous = token
    parts.append((part_start, end))
    return parts


def _parameter_text(tokens: list[Token], start: int, end: int) -> str:
    return " ".join(t.value for t in tokens[start:end])


def _parse_parameters(tokens: list[Token], open_index: int, close_index: int) -> tuple[tuple[str, ...], bool]:
    parts = _split_top_level(tokens, open_index + 1, close_index)
    parameters: list[str] = []
    for start, end in parts:
        if start >= end:
            continue
        values = [t.value for t in tokens[start:end]]
        if values == ["..."]:
            continue
        if len(values) == 1 and values[0] == "void":
            continue
        parameters.append(_parameter_text(tokens, start, end))
    return tuple(parameters), True


def _ctor_body(tokens: list[Token], forward: dict[int, int], colon: int, limit: int) -> int | None:
    j = colon + 1
    while j < limit:
        if tokens[j].value == "{":
            return j
        start = j
        while j < limit and tokens[j].value not in ("(", "{", ";", "}", ",", ")"):
            j += 1
        if j == start or j >= limit:
            return None
        opener = tokens[j].value
        if opener not in ("(", "{"):
            return None
        close = forward.get(j)
        if close is None or close >= limit:
            return None
        j = close + 1
        if j < limit and tokens[j].value == "...":
            j += 1
        if j < limit and tokens[j].value == ",":
            j += 1
            continue
        if j < limit and tokens[j].value == "{":
            return j
        return None
    return None


def _requires_tail(tokens: list[Token], forward: dict[int, int], j: int, limit: int,
                   is_try: bool) -> tuple[int, bool] | None:
    while j < limit:
        v = tokens[j].value
        if v == "{":
            return j, is_try
        if v in (";", "="):
            return None
        if v == "requires":
            k = j + 1
            if k < limit and tokens[k].value == "(":
                close = forward.get(k)
                if close is None or close >= limit:
                    return None
                if close + 1 < limit and tokens[close + 1].value == "{":
                    end = forward.get(close + 1)
                    if end is None or end >= limit:
                        return None
                    j = end + 1
                else:
                    j = close + 1
                continue
            if k < limit and tokens[k].value == "{":
                end = forward.get(k)
                if end is None or end >= limit:
                    return None
                j = end + 1
                continue
            j = k
            continue
        if v in ("(", "["):
            close = forward.get(j)
            if close is None or close >= limit:
                return None
            j = close + 1
            continue
        j += 1
    return None


def _body_after_trailing(tokens: list[Token], forward: dict[int, int],
                         close_index: int, limit: int) -> tuple[int, bool] | None:
    j = close_index + 1
    is_try = False
    while j < limit:
        value = tokens[j].value
        if value == "{":
            return j, is_try
        if value in (";", "=", ",", "}"):
            return None
        if value in ("const", "volatile", "override", "final", "mutable", "constexpr",
                     "consteval", "&", "&&"):
            j += 1
            continue
        if value == "try":
            is_try = True
            j += 1
            continue
        if value in ("__attribute__", "__attribute", "__declspec", "alignas", "_Alignas"):
            j += 1
            if j < limit and tokens[j].value == "(":
                close = forward.get(j)
                if close is None or close >= limit:
                    return None
                j = close + 1
            continue
        if value == "[":
            close = forward.get(j)
            if close is None or close >= limit:
                return None
            j = close + 1
            continue
        if value in ("noexcept", "throw"):
            j += 1
            if j < limit and tokens[j].value == "(":
                close = forward.get(j)
                if close is None or close >= limit:
                    return None
                j = close + 1
            continue
        if value == "->":
            j += 1
            while j < limit:
                v = tokens[j].value
                if v == "{":
                    return j, is_try
                if v in (";", "="):
                    return None
                if v == "try":
                    is_try = True
                    j += 1
                    continue
                if v == "requires":
                    return _requires_tail(tokens, forward, j + 1, limit, is_try)
                if v in ("(", "["):
                    close = forward.get(j)
                    if close is None or close >= limit:
                        return None
                    j = close + 1
                    continue
                j += 1
            return None
        if value == "requires":
            return _requires_tail(tokens, forward, j + 1, limit, is_try)
        if value == ":":
            body = _ctor_body(tokens, forward, j, limit)
            return (body, is_try) if body is not None else None
        body = _kr_body(tokens, forward, j, limit)
        return (body, is_try) if body is not None else None
    return None


def _kr_body(tokens: list[Token], forward: dict[int, int],
             start: int, limit: int) -> int | None:
    """K&R definition: declarations after the identifier list, then a body."""
    j = start
    saw_declaration = False
    while j < limit:
        value = tokens[j].value
        if value == "{":
            return j if saw_declaration else None
        if value == ";":
            saw_declaration = True
            j += 1
            continue
        if tokens[j].kind == "directive":
            j += 1
            continue
        if value in ("}", "=", ")"):
            return None
        if value in ("(", "["):
            close = forward.get(j)
            if close is None or close >= limit:
                return None
            j = close + 1
            continue
        j += 1
    return None


def _function_pointer_signature(tokens: list[Token], forward: dict[int, int],
                                 boundary: int, limit: int) -> tuple[str, int, int, int] | None:
    """Recognize ``return_type (*name(params))(returned_params)``."""
    first_open = None
    i = boundary
    while i < limit:
        value = tokens[i].value
        if value in (";", "{", "}", "="):
            return None
        if value == "(":
            if i > boundary and tokens[i - 1].kind == "ident" and tokens[i - 1].value in _SKIP_PREFIX_CALLS:
                close = forward.get(i)
                if close is None or close >= limit:
                    return None
                i = close + 1
                continue
            first_open = i
            break
        i += 1
    if first_open is None or not any(t.kind == "ident" for t in tokens[boundary:first_open]):
        return None
    outer_close = forward.get(first_open)
    if outer_close is None or outer_close >= limit or outer_close + 1 >= limit:
        return None
    saw_pointer = False
    param_open = None
    for k in range(first_open + 1, outer_close):
        value = tokens[k].value
        if value in ("*", "^"):
            saw_pointer = True
        elif value == "(" and saw_pointer and k > first_open + 1 and tokens[k - 1].kind == "ident":
            param_open = k
            break
    if param_open is None:
        return None
    param_close = forward.get(param_open)
    if param_close is None or param_close != outer_close - 1:
        return None
    name = tokens[param_open - 1].value
    if name in _NOT_NAME_KEYWORDS or not name:
        return None
    returned_open = outer_close + 1
    if tokens[returned_open].value != "(":
        return None
    returned_close = forward.get(returned_open)
    if returned_close is None or returned_close >= limit:
        return None
    return name, param_open, param_close, returned_close


def _try_function(tokens: list[Token], forward: dict[int, int],
                  boundary: int, limit: int) -> _FunctionSpan | None:
    pointer_signature = _function_pointer_signature(tokens, forward, boundary, limit)
    if pointer_signature is not None:
        name, param_open, param_close, trailing_close = pointer_signature
    else:
        param_open = _find_param_open(tokens, forward, boundary, limit)
        if param_open is None:
            return None
        param_close = forward.get(param_open)
        if param_close is None or param_close >= limit:
            return None
        extracted = _extract_name(tokens, boundary, param_open)
        if extracted is None:
            return None
        name, name_start = extracted
        if name in _NOT_NAME_KEYWORDS or not name:
            return None
        if not _prefix_is_declaration(tokens, boundary, name_start):
            return None
        trailing_close = param_close
    body_result = _body_after_trailing(tokens, forward, trailing_close, limit)
    if body_result is None:
        return None
    body_open, is_try = body_result
    end_index = forward.get(body_open)
    if end_index is None:
        return None
    if is_try:
        while end_index + 1 < limit and tokens[end_index + 1].value == "catch":
            catch_index = end_index + 1
            if catch_index + 1 >= limit or tokens[catch_index + 1].value != "(":
                break
            paren_close = forward.get(catch_index + 1)
            if paren_close is None or paren_close + 1 >= limit or tokens[paren_close + 1].value != "{":
                break
            block_close = forward.get(paren_close + 1)
            if block_close is None or block_close >= limit:
                break
            end_index = block_close
    parameters, _ = _parse_parameters(tokens, param_open, param_close)
    long_name = f"{name}({', '.join(parameters)})"
    return _FunctionSpan(name, long_name, boundary, body_open, end_index,
                         param_open, param_close, parameters)


def _class_name(tokens: list[Token], keyword_index: int, limit: int) -> str:
    i = keyword_index + 1
    candidates: list[str] = []
    while i < limit:
        value = tokens[i].value
        if tokens[i].kind == "op" and value in ("{", ":", ";", "<"):
            break
        if tokens[i].kind == "op" and value == "[":
            i += 1
            continue
        if tokens[i].kind == "ident" and value not in ("final", "alignas", "__declspec", "__attribute__"):
            candidates.append(value)
        i += 1
    return candidates[-1] if candidates else ""


def _namespace_name(tokens: list[Token], keyword_index: int, limit: int) -> str:
    parts: list[str] = []
    i = keyword_index + 1
    while i < limit:
        token = tokens[i]
        value = token.value
        if value == "{":
            break
        if token.kind == "ident" and value not in ("inline", "::"):
            parts.append(value)
        elif value not in ("::",):
            break
        i += 1
    return "::".join(parts)


def _classify_block(tokens: list[Token], boundary: int, brace_index: int) -> tuple[str, str]:
    keyword = None
    keyword_index = boundary
    i = boundary
    while i < brace_index:
        token = tokens[i]
        if token.kind == "ident" and token.value in ("namespace", "class", "struct", "union", "enum", "extern"):
            keyword, keyword_index = token.value, i
        if token.kind == "ident" and token.value == "template":
            # A template clause does not hide a later class keyword.
            pass
        i += 1
    if keyword == "namespace":
        return "namespace", _namespace_name(tokens, keyword_index, brace_index)
    if keyword in ("class", "struct", "union"):
        return "class", _class_name(tokens, keyword_index, brace_index)
    if keyword == "enum":
        return "enum", ""
    if keyword == "extern":
        return "extern", ""
    return "other", ""


class _StructureScanner:
    def __init__(self, tokens: list[Token], forward: dict[int, int]) -> None:
        self.tokens = tokens
        self.forward = forward
        self.spans: list[_FunctionSpan] = []
        self.diagnostics: list[str] = []
        self.max_depth_reached = 0

    def _add_span(self, parsed: _FunctionSpan, boundary: int, prefix: str,
                  namespace_prefix: str) -> None:
        is_friend = any(t.kind == "ident" and t.value == "friend"
                        for t in self.tokens[boundary:parsed.param_open])
        target = namespace_prefix if is_friend else prefix
        if target and not parsed.name.startswith(target):
            old_name = parsed.name
            parsed.name = target + parsed.name
            parsed.long_name = parsed.long_name.replace(old_name, parsed.name, 1)
        self.spans.append(parsed)

    def scan(self, start: int, end: int, prefix: str = "", depth: int = 0,
             boundary: int | None = None, namespace_prefix: str = "") -> None:
        if depth > 100:
            self.diagnostics.append("container nesting is too deep; nested block skipped")
            return
        self.max_depth_reached = max(self.max_depth_reached, depth)
        i = start if boundary is None else boundary
        boundary = start
        while i < end:
            token = self.tokens[i]
            value = token.value
            if token.kind == "directive":
                i += 1
                boundary = i
                continue
            if value == ";":
                if self.tokens[boundary].kind != "directive":
                    parsed = _try_function(self.tokens, self.forward, boundary, end)
                    if parsed is not None:
                        self._add_span(parsed, boundary, prefix, namespace_prefix)
                        i = parsed.end_index + 1
                        boundary = i
                        continue
                i += 1
                boundary = i
                continue
            if value == ":":
                if i > boundary and self.tokens[i - 1].kind == "ident" and self.tokens[i - 1].value in _ACCESS_LABELS:
                    i += 1
                    boundary = i
                    continue
                i += 1
                continue
            if token.kind == "op" and value in ("(", "["):
                close = self.forward.get(i)
                if close is not None and close < end:
                    i = close + 1
                else:
                    i += 1
                continue
            if value == "{":
                parsed = _try_function(self.tokens, self.forward, boundary, end)
                if parsed is not None:
                    self._add_span(parsed, boundary, prefix, namespace_prefix)
                    i = parsed.end_index + 1
                    boundary = i
                    continue
                close = self.forward.get(i)
                kind, name = _classify_block(self.tokens, boundary, i)
                if close is None:
                    self.diagnostics.append(f"unbalanced '{{' near line {token.line}")
                    return
                if kind in ("namespace", "class", "extern"):
                    child_prefix = prefix
                    if name:
                        child_prefix = f"{prefix}{name}::"
                    if kind == "namespace":
                        child_namespace = f"{namespace_prefix}{name}::" if name else namespace_prefix
                    else:
                        child_namespace = namespace_prefix
                    self.scan(i + 1, close, child_prefix, depth + 1,
                              namespace_prefix=child_namespace)
                i = close + 1
                boundary = i
                continue
            i += 1
        if depth == 0:
            # Closing tokens at root are checked by the pairing pass.
            pass


def _operator_name_indices(tokens: list[Token]) -> set[int]:
    skipped: set[int] = set()
    for i, token in enumerate(tokens):
        if token.kind == "ident" and token.value == "operator" and i + 1 < len(tokens):
            nxt = tokens[i + 1]
            if nxt.kind == "op" or nxt.kind == "ident" and nxt.value in ("and", "or", "not", "xor", "bitand", "bitor", "compl", "not_eq"):
                skipped.add(i + 1)
    return skipped


def _known_types(tokens: list[Token]) -> set[str]:
    known = set(_TYPE_WORDS)
    i = 0
    n = len(tokens)
    while i < n:
        token = tokens[i]
        value = token.value
        if token.kind == "ident" and value in ("class", "struct", "union", "enum"):
            j = i + 1
            candidates: list[str] = []
            stopper = ""
            while j < n:
                tv = tokens[j].value
                if tokens[j].kind == "ident":
                    if tv not in ("class", "struct", "final", "alignas", "__declspec", "__attribute__"):
                        candidates.append(tv)
                    j += 1
                    continue
                if tv == "(":
                    # Skip macro-like attribute calls between keyword and name.
                    close = j
                    depth = 0
                    while close < n:
                        if tokens[close].value == "(":
                            depth += 1
                        elif tokens[close].value == ")":
                            depth -= 1
                            if depth == 0:
                                break
                        close += 1
                    j = close + 1
                    continue
                if tv in ("{", ":", ";", "<", ","):
                    stopper = tv
                break
            if candidates:
                known.add(candidates[0] if stopper == ";" and len(candidates) > 1 else candidates[-1])
        if token.kind == "ident" and value == "using" and i + 2 < n and tokens[i + 1].kind == "ident" and tokens[i + 2].value == "=":
            known.add(tokens[i + 1].value)
        if token.kind == "ident" and value == "typedef":
            j = i + 1
            top_level: list[str] = []
            pointer_aliases: list[str] = []
            braces = parens = brackets = 0
            while j < n:
                tv = tokens[j].value
                if tv == "{":
                    braces += 1
                elif tv == "}":
                    braces = max(0, braces - 1)
                elif tv == "(":
                    parens += 1
                elif tv == ")":
                    parens = max(0, parens - 1)
                elif tv == "[":
                    brackets += 1
                elif tv == "]":
                    brackets = max(0, brackets - 1)
                elif tv == ";" and braces == parens == brackets == 0:
                    break
                elif braces == parens == brackets == 0 and tokens[j].kind == "ident":
                    top_level.append(tv)
                elif (braces == brackets == 0 and parens > 0 and tv in ("*", "&")
                      and j + 1 < n and tokens[j + 1].kind == "ident"):
                    pointer_aliases.append(tokens[j + 1].value)
                j += 1
            if top_level:
                known.add(top_level[-1])
            known.update(pointer_aliases)
        if token.kind == "ident" and value == "template" and i + 1 < n and tokens[i + 1].value == "<":
            j = i + 2
            depth = 1
            expect_name = False
            while j < n and depth:
                tv = tokens[j].value
                if tv == "<": depth += 1
                elif tv == ">": depth -= 1
                elif tv == ">>": depth = max(0, depth - 2)
                elif depth == 1 and tokens[j].kind == "ident" and tv in ("typename", "class"):
                    expect_name = True
                elif expect_name and tokens[j].kind == "ident":
                    known.add(tv)
                    expect_name = False
                elif tokens[j].value == "," and depth == 1:
                    expect_name = False
                j += 1
        i += 1
    return known


def _type_like(value: str, known: set[str]) -> bool:
    if value in known:
        return True
    if value.endswith("_t") and len(value) > 2:
        return True
    return bool(value) and value[0].isupper() and any(c.islower() for c in value)


def _has_top_level_delimiter(tokens: list[Token], start: int, end: int,
                             delimiters: tuple[str, ...]) -> bool:
    depth = 0
    for k in range(start, end):
        value = tokens[k].value
        if value in ("(", "[", "{"):
            depth += 1
        elif value in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif depth == 0 and value in delimiters:
            return True
    return False


def _declarator_initializer_follows(tokens: list[Token], index: int,
                                    allow_direct_init: bool = False) -> bool:
    """After a declarator operator: is the name followed by a declaration initializer?"""
    j, n = index + 1, len(tokens)
    if j >= n:
        return False
    if tokens[j].value == "[":
        depth = 0
        while j < n:
            if tokens[j].value == "[":
                depth += 1
            elif tokens[j].value == "]":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            elif depth == 0 and tokens[j].value in (";", "{", "}"):
                return False
            j += 1
    elif tokens[j].kind == "ident":
        j += 1
    else:
        return False
    # Arrays of pointers: ``T *items[4] = ...``.
    while j < n and tokens[j].value == "[":
        depth = 0
        while j < n:
            if tokens[j].value == "[":
                depth += 1
            elif tokens[j].value == "]":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
    if j >= n:
        return False
    if tokens[j].value in ("=", ":"):
        return True
    # ``int&& x(1)`` / ``int&& x{1}`` is a declaration only when the left token
    # is definitely a type. ``Foo && bar(1)`` with a variable Foo is a call.
    return allow_direct_init and tokens[j].value in ("(", "{")


def _is_strong_type_token(tokens: list[Token], index: int, known: set[str]) -> bool:
    if index <= 0:
        return False
    prev = tokens[index - 1]
    if prev.kind != "ident":
        return False
    return (prev.value in known or (index >= 2 and tokens[index - 2].value == "::")
            or (prev.value.endswith("_t") and len(prev.value) > 2))


def _lambda_template_params_before(tokens: list[Token], close_index: int) -> bool:
    close = tokens[close_index].value
    if close == ">":
        depth = 1
    elif close == ">>":
        depth = 2
    else:
        return False
    i = close_index - 1
    while i >= 0:
        value = tokens[i].value
        if value == ">":
            depth += 1
        elif value == ">>":
            depth += 2
        elif value == "<":
            depth -= 1
            if depth == 0:
                return i > 0 and tokens[i - 1].value == "]"
        elif value in (";", "{", "}"):
            return False
        i -= 1
    return False


def _in_explicit_lambda_params(tokens: list[Token], index: int,
                               backward: dict[int, int] | None) -> bool:
    if backward is None:
        return False
    j = index - 1
    while j >= 0:
        value = tokens[j].value
        if value in (")", "]") and j in backward:
            j = backward[j] - 1
            continue
        if value == "(":
            return (j > 0 and tokens[j - 1].value in (">", ">>")
                    and _lambda_template_params_before(tokens, j - 1))
        if value in ("{", "}"):
            break
        j -= 1
    return False


def _expression_before(tokens: list[Token], index: int, known: set[str],
                       decl_ranges: list[tuple[int, int]],
                       body_ranges: list[tuple[int, int]],
                       backward: dict[int, int] | None = None) -> bool:
    """Heuristic: is the candidate operator in an expression rather than a declaration?"""
    for lo, hi in decl_ranges:
        if lo <= index <= hi:
            # Default arguments can contain expressions; an '=' before the operator wins.
            for k in range(index - 1, lo - 1, -1):
                if tokens[k].value == ",":
                    break
                if tokens[k].value == "=":
                    return True
            return False
    def owner_result(open_index: int) -> bool:
        owner = tokens[open_index - 1] if open_index > 0 else None
        if (owner is not None and owner.kind == "op" and owner.value in (">", ">>")
                and _lambda_template_params_before(tokens, open_index - 1)):
            return False  # generic lambda: []<typename T>(T&& value)
        if owner is not None and owner.kind == "ident" and owner.value in _CONTROL_PAREN_KEYWORDS:
            if owner.value == "catch":
                return False
            if owner.value in ("switch", "while"):
                return True
            if owner.value == "for":
                if _has_top_level_delimiter(tokens, open_index + 1, index, (";", ":")):
                    return True
                return not _declarator_initializer_follows(
                    tokens, index, allow_direct_init=_is_strong_type_token(tokens, index, known))
            if owner.value == "if":
                if _has_top_level_delimiter(tokens, open_index + 1, index, (";",)):
                    return True
                return not _declarator_initializer_follows(
                    tokens, index, allow_direct_init=_is_strong_type_token(tokens, index, known))
            return True
        if owner is not None and owner.kind == "op" and owner.value == "]":
            return False  # lambda parameter list: [](T&& value)
        if owner is not None and owner.kind == "ident" and owner.value not in ("operator",):
            # Inside a function body a plain call/group is an expression; outside it,
            # a parenthesised list is normally parameters.
            return any(lo < index < hi for lo, hi in body_ranges)
        return True

    # An enclosing control header can contain semicolons before the candidate
    # (``for (int i = 0; Foo && bar(i); ++i)``), so find the innermost unmatched
    # '(' using the bracket map before falling back to statement scanning.
    if backward is not None:
        j = index - 1
        while j >= 0:
            value = tokens[j].value
            if value in (")", "]") and j in backward:
                j = backward[j] - 1
                continue
            if value == "(":
                return owner_result(j)
            if value in ("{", "}"):
                break
            j -= 1

    pair_depth = 0
    j = index - 1
    while j >= 0:
        value = tokens[j].value
        if value in (")", "]"):
            pair_depth += 1
        elif value in ("(", "["):
            if pair_depth:
                pair_depth -= 1
            else:
                return owner_result(j)
        elif pair_depth == 0 and value in (";", "{", "}", ":"):
            return False
        elif pair_depth == 0 and value in ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "==", "!=", "&&", "||", "?", "return", "throw", "case", "else", "do"):
            return True
        j -= 1
    return False


def _cast_before(tokens: list[Token], close_paren: int, backward: dict[int, int],
                 known: set[str]) -> bool:
    open_paren = backward.get(close_paren)
    if open_paren is None or open_paren == 0:
        return False
    owner = tokens[open_paren - 1]
    if owner.kind == "ident" and owner.value in _CAST_FORBIDDEN_OWNERS:
        return False
    inside = tokens[open_paren + 1:close_paren]
    if not inside:
        return False
    allowed_ops = {"::", "*", "&", "&&", "<", ">", ">>", ",", "[", "]", ".", "...", "const", "volatile"}
    has_type = False
    for token in inside:
        if token.kind == "ident":
            if token.value in _ALLOWED_CAST_WORDS or _type_like(token.value, known):
                has_type = True
            else:
                return False
        elif token.kind == "op" and token.value in allowed_ops:
            continue
        elif token.kind in ("number", "string", "char"):
            return False
        else:
            return False
    return has_type


def _can_end_expression(token: Token | None) -> bool:
    if token is None:
        return False
    if token.kind in ("number", "string", "char"):
        return True
    if token.kind == "ident":
        if token.value in _TYPE_WORDS or token.value in _EXPRESSION_KEYWORDS:
            return False
        return True
    return token.value in (")", "]", "}", "++", "--")


def _classify_star(tokens: list[Token], i: int, backward: dict[int, int],
                   known: set[str], decl_ranges: list[tuple[int, int]],
                   body_ranges: list[tuple[int, int]]) -> bool:
    if i == 0:
        return True
    prev = tokens[i - 1]
    value = prev.value
    if prev.kind in ("number", "string", "char"):
        return False
    if value == ")":
        return _cast_before(tokens, i - 1, backward, known)
    if value in ("]", "}"):
        return False
    if value in ("++", "--"):
        return True
    if prev.kind == "ident":
        if value in _EXPRESSION_KEYWORDS:
            return True
        qualified = i >= 2 and tokens[i - 2].value == "::"
        if _type_like(value, known) or qualified:
            return not _expression_before(tokens, i, known, decl_ranges, body_ranges, backward)
        return False
    if value in (">", ">>"):
        return not _expression_before(tokens, i, known, decl_ranges, body_ranges, backward)
    # Operators and opening delimiters expect an operand: unary *.
    if value in (".", ".*", "->", "->*"):
        return False
    return True


def _in_reference_declarator(tokens: list[Token], i: int, known: set[str],
                             decl_ranges: list[tuple[int, int]], backward: dict[int, int],
                             body_ranges: list[tuple[int, int]]) -> bool:
    if _expression_before(tokens, i, known, decl_ranges, body_ranges, backward):
        return False
    j = i - 1
    while j >= 0:
        token = tokens[j]
        value = token.value
        if value in (";", "{", "}", "=", "return", "case", "?", ":"):
            break
        if token.kind == "ident" and _type_like(value, known):
            return True
        if token.kind == "ident" and value in _TYPE_WORDS:
            return True
        if value == ")" and j in backward:
            j = backward[j] - 1
            continue
        if value in (">", ">>"):
            return True
        j -= 1
    return False


def _in_lambda_capture(tokens: list[Token], i: int, backward: dict[int, int]) -> bool:
    j = i - 1
    while j >= 0:
        value = tokens[j].value
        if value == "]":
            opener = backward.get(j)
            if opener is None:
                return False
            j = opener - 1
            continue
        if value == "[":
            owner = tokens[j - 1] if j > 0 else None
            if owner is None:
                return True
            if owner.kind == "ident":
                return owner.value in _EXPRESSION_KEYWORDS | {"else", "do"}
            if owner.kind == "op":
                return owner.value not in (")", "]", "}")
            return False
        if value in (";", "{", "}"):
            return False
        j -= 1
    return False


def _classify_amp(tokens: list[Token], i: int, backward: dict[int, int],
                  known: set[str], decl_ranges: list[tuple[int, int]],
                  body_ranges: list[tuple[int, int]]) -> bool:
    if i == 0:
        return True
    if _in_lambda_capture(tokens, i, backward):
        return False
    prev = tokens[i - 1]
    value = prev.value
    if value == ")" and _cast_before(tokens, i - 1, backward, known):
        return True
    if prev.kind in ("number", "string", "char"):
        return False
    if value in (")", "]", "}", "++", "--"):
        return False
    if prev.kind == "ident":
        if value in _EXPRESSION_KEYWORDS:
            return True
        if _type_like(value, known):
            return False  # reference declarator or bitwise operand, not address-of
        return False  # a value on the left makes '&' bitwise AND
    if value in (">", ">>", "*", "&", "&&"):
        if _in_reference_declarator(tokens, i, known, decl_ranges, backward, body_ranges):
            return False
        # &*p in an expression is address-of, while int*& is a reference declarator.
        if value in ("*", "&", "&&"):
            return _expression_before(tokens, i, known, decl_ranges, body_ranges, backward)
        return False
    if value in (".", ".*", "->", "->*"):
        return False
    # An opening delimiter/operator before '&' means unary address-of.
    return True


def _is_rvalue_ref(tokens: list[Token], i: int, known: set[str],
                   decl_ranges: list[tuple[int, int]],
                   body_ranges: list[tuple[int, int]],
                   backward: dict[int, int] | None = None) -> bool:
    if i == 0 or i + 1 >= len(tokens):
        return False
    prev, nxt = tokens[i - 1], tokens[i + 1]
    in_parameter_list = any(lo <= i <= hi for lo, hi in decl_ranges)
    qualified = i >= 2 and tokens[i - 2].value == "::"
    if prev.kind == "ident" and (_type_like(prev.value, known) or qualified or in_parameter_list
                                 or _in_explicit_lambda_params(tokens, i, backward)):
        pass
    elif prev.value in (">", ">>") and prev.kind == "op":
        pass
    else:
        return False
    if nxt.kind != "ident":
        if nxt.value in (">", ">>", ",", ")", ";", "{", "...", "["):
            return True
        if nxt.value != "&":
            return False
    return not _expression_before(tokens, i, known, decl_ranges, body_ranges, backward)


def _count_operator_usages(tokens: list[Token], backward: dict[int, int],
                           known: set[str], decl_ranges: list[tuple[int, int]],
                           body_ranges: list[tuple[int, int]], cpp_alt: bool,
                           non_pointer_arrows: set[int]) -> tuple[int, int, int]:
    skip = _operator_name_indices(tokens)
    pointer = logical = conditional = 0
    for i, token in enumerate(tokens):
        if i in skip or token.kind == "directive":
            continue
        value = token.value
        if token.kind == "op":
            if value in ("->", "->*", ".*"):
                if i not in non_pointer_arrows:
                    pointer += 1
            elif value == "*":
                if _classify_star(tokens, i, backward, known, decl_ranges, body_ranges):
                    pointer += 1
            elif value == "&":
                if _classify_amp(tokens, i, backward, known, decl_ranges, body_ranges):
                    pointer += 1
            elif value == "!":
                logical += 1
            elif value == "||":
                logical += 1
            elif value == "&&":
                if not _is_rvalue_ref(tokens, i, known, decl_ranges, body_ranges, backward):
                    logical += 1
        elif token.kind == "ident":
            if value in _CONDITIONAL_KEYWORDS:
                conditional += 1
            if cpp_alt and value in ("and", "or", "not") and not (i > 0 and tokens[i - 1].value == "operator"):
                logical += 1
    return pointer, logical, conditional


def _disabled_ranges(comments: Iterable) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start = None
    for comment in comments:
        text = comment.value
        # Directives are expected in comments. Process markers in source order.
        events: list[tuple[int, str]] = []
        for marker, kind in (("XLIZARD_DISABLE", "off"), ("XLIZARD_ENABLE", "on")):
            position = text.find(marker)
            while position != -1:
                events.append((position, kind))
                position = text.find(marker, position + len(marker))
        events.sort()
        for _, kind in events:
            if kind == "off" and start is None:
                start = comment.start_line
            elif kind == "on" and start is not None:
                ranges.append((start, comment.end_line))
                start = None
    if start is not None:
        ranges.append((start, 10**12))
    return ranges


def _lambda_trailing_arrows(tokens: list[Token], forward: dict[int, int]) -> set[int]:
    """Identify ``-> type`` in lambda declarations inside function bodies."""
    found: set[int] = set()
    allowed = {"::", "<", ">", ">>", "*", "&", "&&", "[", "]", ",", "..."}
    for i, token in enumerate(tokens):
        if token.value != "->" or i == 0 or tokens[i - 1].value != ")":
            continue
        j = i + 1
        while j < len(tokens):
            current = tokens[j]
            value = current.value
            if value == "{":
                found.add(i)
                break
            if current.kind == "ident":
                j += 1
                continue
            if current.kind == "op" and value in allowed:
                j += 1
                continue
            if value == "(" and j > 0 and tokens[j - 1].value in ("decltype", "typeof", "__typeof__", "noexcept"):
                close = forward.get(j)
                if close is None:
                    break
                j = close + 1
                continue
            break
    return found


def _function_is_disabled(start_line: int, ranges: list[tuple[int, int]]) -> bool:
    return any(lo <= start_line <= hi for lo, hi in ranges)


def _language_from_filename(filename: str) -> str:
    suffix = Path(filename.replace("\\", "/")).suffix
    if suffix == ".C":
        return "cpp"
    if suffix.lower() in C_SUFFIXES:
        return "c"
    return "cpp"


def _cognitive_complexity(tokens: list[Token], span: _FunctionSpan, known: set[str],
                          decl_ranges: list[tuple[int, int]],
                          body_ranges: list[tuple[int, int]],
                          backward: dict[int, int], cpp_alt: bool) -> int:
    """Nesting-aware heuristic inspired by cognitive complexity.

    Control-flow keywords cost 1 plus the current curly-brace depth inside the
    function. ``else`` costs 1 (an immediately following ``if`` is not charged
    again), ``goto`` and ``?`` cost 1. Consecutive uses of the same logical
    operator cost 1; switching between ``&&`` and ``||`` costs another 1.
    """
    score = 0
    brace_depth = 0
    logical_kind: str | None = None
    for idx in range(span.body_open + 1, span.end_index):
        token = tokens[idx]
        value = token.value
        if token.kind == "op":
            if value == "{":
                brace_depth += 1
                logical_kind = None
            elif value == "}":
                brace_depth = max(0, brace_depth - 1)
                logical_kind = None
            elif value in (";", ",", ")", "]", ":", "?"):
                if value == "?":
                    score += 1
                logical_kind = None
            elif value in ("&&", "||"):
                if value == "&&" and _is_rvalue_ref(tokens, idx, known, decl_ranges, body_ranges, backward):
                    continue
                if logical_kind != value:
                    score += 1
                    logical_kind = value
            continue
        if token.kind != "ident":
            continue
        if value == "if":
            if idx > 0 and tokens[idx - 1].value == "else":
                continue
            score += 1 + brace_depth
        elif value == "else":
            score += 1
        elif value in ("for", "while", "switch", "catch", "do"):
            if value == "while" and idx > 0 and tokens[idx - 1].value == "}":
                opening = backward.get(idx - 1)
                if opening is not None and opening > 0 and tokens[opening - 1].value == "do":
                    continue
            score += 1 + brace_depth
        elif value == "goto":
            score += 1
        elif cpp_alt and value in ("and", "or"):
            if idx > 0 and tokens[idx - 1].value == "operator":
                continue
            kind = "&&" if value == "and" else "||"
            if logical_kind != kind:
                score += 1
                logical_kind = kind
    return score


def analyze_source(source: str, filename: str = "<string>", language: str | None = None) -> FileInfo:
    """Analyze one C or C++ translation unit held in memory."""
    if language is None:
        language = _language_from_filename(filename)
    language = language.lower()
    lexxed: LexedSource = lex(source)
    tokens = list(lexxed.tokens)
    forward, backward = _pairs(tokens)
    scanner = _StructureScanner(tokens, forward)
    diagnostics = list(lexxed.diagnostics)
    if tokens:
        scanner.scan(0, len(tokens))
    diagnostics.extend(scanner.diagnostics)
    open_braces = sum(1 for t in tokens if t.kind == "op" and t.value == "{")
    close_braces = sum(1 for t in tokens if t.kind == "op" and t.value == "}")
    if open_braces != close_braces:
        if not any("unbalanced" in d for d in diagnostics):
            diagnostics.append("unbalanced braces in file")

    span_ranges = [(span.param_open + 1, span.param_close - 1) for span in scanner.spans]
    body_ranges = [(span.body_open, span.end_index) for span in scanner.spans]
    known = _known_types(tokens)
    disabled = _disabled_ranges(lexxed.comments)
    cpp_alt = language != "c"

    functions: list[FunctionInfo] = []
    for span in scanner.spans:
        start_token = tokens[span.start_index]
        end_token = tokens[span.end_index]
        start_line, end_line = start_token.line, end_token.end_line
        nloc = sum(1 for line in range(start_line, end_line + 1) if line in lexxed.code_lines)
        token_count = span.end_index - span.start_index + 1
        ccn = 1
        cognitive = _cognitive_complexity(tokens, span, known, span_ranges, body_ranges, backward, cpp_alt)
        depth = max_depth = 0
        for idx in range(span.body_open + 1, span.end_index):
            t = tokens[idx]
            if t.kind == "directive":
                if t.value in _CCN_DIRECTIVES:
                    ccn += 1
            elif t.kind == "ident":
                if t.value in _CCN_KEYWORDS:
                    ccn += 1
                elif cpp_alt and t.value in ("and", "or") and not (idx > 0 and tokens[idx - 1].value == "operator"):
                    ccn += 1
            elif t.kind == "op":
                if t.value == "&&":
                    if not _is_rvalue_ref(tokens, idx, known, span_ranges, body_ranges, backward):
                        ccn += 1
                elif t.value in ("||", "?"):
                    ccn += 1
                elif t.value == "{":
                    depth += 1
                    if depth > max_depth:
                        max_depth = depth
                elif t.value == "}":
                    depth = max(0, depth - 1)
        functions.append(FunctionInfo(
            name=span.name,
            filename=filename,
            start_line=start_line,
            end_line=end_line,
            nloc=nloc,
            token_count=token_count,
            parameter_count=len(span.parameters),
            cyclomatic_complexity=ccn,
            cognitive_complexity=cognitive,
            max_block_depth=max_depth,
            disabled=_function_is_disabled(start_line, disabled),
            long_name=span.long_name,
            parameters=span.parameters,
        ))

    non_pointer_arrows: set[int] = set()
    for span in scanner.spans:
        for idx in range(span.param_close + 1, span.body_open):
            if tokens[idx].value == "->":
                non_pointer_arrows.add(idx)
    non_pointer_arrows.update(_lambda_trailing_arrows(tokens, forward))
    pointer_ops, logical_ops, conditional = _count_operator_usages(
        tokens, backward, known, span_ranges, body_ranges, cpp_alt, non_pointer_arrows)
    code_line_count = len(lexxed.code_lines)
    comment_line_count = len(lexxed.comment_lines)
    denominator = code_line_count + comment_line_count
    comment_pct = round(comment_line_count / denominator * 100, 2) if denominator else 0.0
    max_depth = max((f.max_block_depth for f in functions if not f.disabled), default=0)
    return FileInfo(
        filename=filename,
        language=language,
        functions=functions,
        token_count=len(tokens),
        total_lines=lexxed.total_lines,
        lines_of_code=code_line_count,
        comment_lines=comment_line_count,
        pure_comment_lines=len(lexxed.pure_comment_lines),
        mixed_lines=len(lexxed.mixed_lines),
        blank_lines=lexxed.blank_line_count,
        comment_percentage=comment_pct,
        max_block_depth=max_depth,
        pointer_operations=pointer_ops,
        preprocessor_directives=len(lexxed.directives),
        logical_operators=logical_ops,
        conditional_statements=conditional,
        diagnostics=tuple(diagnostics),
    )


def analyze_file(filename: str | Path, *, encoding: str | None = None,
                 max_file_size: int = 10 * 1024 * 1024,
                 language: str | None = None) -> FileInfo:
    """Read and analyze one file. Only explicit local paths are read."""
    path = Path(filename)
    if max_file_size and path.stat().st_size > max_file_size:
        raise ValueError(f"file exceeds maximum size of {max_file_size} bytes")
    data = path.read_bytes()
    text: str
    if encoding:
        text = data.decode(encoding, errors="replace")
    else:
        for candidate in ("utf-8-sig", "utf-16", "cp1251", "latin-1"):
            if candidate == "utf-16" and not (data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff")):
                continue
            try:
                text = data.decode(candidate)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = data.decode("utf-8", errors="replace")
    return analyze_source(text, str(filename), language=language)
