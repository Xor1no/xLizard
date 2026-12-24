"""Public result types for source analysis and threshold checks."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FunctionInfo:
    name: str
    filename: str
    start_line: int
    end_line: int
    nloc: int
    token_count: int
    parameter_count: int
    cyclomatic_complexity: int = 1
    cognitive_complexity: int = 0
    max_block_depth: int = 0
    disabled: bool = False
    long_name: str = ""
    parameters: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.long_name:
            self.long_name = self.name

    @property
    def length(self) -> int:
        return self.end_line - self.start_line + 1

    @property
    def ccn(self) -> int:
        return self.cyclomatic_complexity

    @property
    def cognitive(self) -> int:
        return self.cognitive_complexity

    @property
    def max_depth(self) -> int:
        return self.max_block_depth

    @property
    def location(self) -> str:
        return f"{self.name}@{self.start_line}-{self.end_line}@{self.filename}"

    @property
    def unqualified_name(self) -> str:
        return self.name.rsplit("::", 1)[-1]

    def metric_values(self) -> dict[str, int]:
        return {
            "cyclomatic_complexity": self.cyclomatic_complexity,
            "cognitive_complexity": self.cognitive_complexity,
            "nloc": self.nloc,
            "token_count": self.token_count,
            "parameter_count": self.parameter_count,
            "length": self.length,
            "max_block_depth": self.max_block_depth,
        }


@dataclass(slots=True)
class FileInfo:
    filename: str
    language: str
    functions: list[FunctionInfo] = field(default_factory=list)
    token_count: int = 0
    total_lines: int = 0
    lines_of_code: int = 0
    comment_lines: int = 0
    pure_comment_lines: int = 0
    mixed_lines: int = 0
    blank_lines: int = 0
    comment_percentage: float = 0.0
    max_block_depth: int = 0
    pointer_operations: int = 0
    preprocessor_directives: int = 0
    logical_operators: int = 0
    conditional_statements: int = 0
    diagnostics: tuple[str, ...] = ()

    @property
    def function_list(self) -> list[FunctionInfo]:
        return self.functions

    @property
    def function_count(self) -> int:
        return len(self.functions)

    @property
    def active_functions(self) -> list[FunctionInfo]:
        return [function for function in self.functions if not function.disabled]

    @property
    def active_function_count(self) -> int:
        return sum(not function.disabled for function in self.functions)

    @property
    def disabled_function_count(self) -> int:
        return sum(function.disabled for function in self.functions)

    @property
    def cyclomatic_complexity(self) -> int:
        return sum(f.cyclomatic_complexity for f in self.active_functions)

    @property
    def average_cyclomatic_complexity(self) -> float:
        active = self.active_functions
        return sum(f.cyclomatic_complexity for f in active) / len(active) if active else 0.0

    @property
    def max_cyclomatic_complexity(self) -> int:
        return max((f.cyclomatic_complexity for f in self.active_functions), default=0)

    @property
    def max_cognitive_complexity(self) -> int:
        return max((f.cognitive_complexity for f in self.active_functions), default=0)

    def metric_values(self) -> dict[str, int | float]:
        return {
            "comment_percentage": self.comment_percentage,
            "lines_of_code": self.lines_of_code,
            "comment_lines": self.comment_lines,
            "max_block_depth": self.max_block_depth,
            "pointer_operations": self.pointer_operations,
            "preprocessor_directives": self.preprocessor_directives,
            "logical_operators": self.logical_operators,
            "conditional_statements": self.conditional_statements,
            # Thresholds ignore functions disabled by XLIZARD_DISABLE.
            "function_count": self.active_function_count,
        }


@dataclass(frozen=True, slots=True)
class Violation:
    filename: str
    scope: str          # "function" or "file"
    name: str
    metric: str
    value: float
    threshold: float
    line: int = 0
    message: str = ""

    @property
    def sort_key(self) -> tuple[str, int, str, str]:
        return (self.filename, self.line, self.name, self.metric)


FileInformation = FileInfo
