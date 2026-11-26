"""Structured outputs of the agents and of the verification step (design §4, §5.2).

Every LLM output is converted into one of these models. Validators live here,
so an invalid specification can never enter the graph.
"""

from __future__ import annotations

import ast
import keyword
import re
from typing import ClassVar, Final, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

MODULE_NAME: Final = "solution"
SOLUTION_FILE: Final = "solution.py"
TESTS_FILE: Final = "test_solution.py"
EXAMPLES_FILE: Final = "test_examples.py"

TestFile = Literal["test_solution.py", "test_examples.py"]
Stage = Literal["syntax", "imports", "lint", "types", "collection", "tests", "timeout"]

_SNAKE_CASE = re.compile(r"^[a-z_][a-z0-9_]*$")


def is_expression(source: str) -> bool:
    """Is `source` a valid standalone Python expression?"""
    try:
        ast.parse(source, mode="eval")
    except SyntaxError:
        return False
    return True


def parse_signature(signature: str) -> ast.FunctionDef:
    """Parse a signature such as `def f(x: int) -> int`.

    A trailing `:` is optional. Raises ValueError if the signature is invalid.
    """
    head = signature.strip().removesuffix(":")
    try:
        module = ast.parse(f"{head}:\n    ...\n")
    except SyntaxError as exc:
        raise ValueError(f"could not parse signature: {exc.msg}") from exc
    if len(module.body) != 1 or not isinstance(module.body[0], ast.FunctionDef):
        raise ValueError("signature must be a single `def` statement")
    return module.body[0]


def called_name(call: str) -> str | None:
    """`top_words('a', 1)` -> `top_words`. Returns None if it is not a call."""
    try:
        node = ast.parse(call, mode="eval").body
    except SyntaxError:
        return None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id
    return None


# ---------------------------------------------------------------- Analyst (§4.1)


class Param(BaseModel):
    name: str
    type: str
    description: str
    constraints: str | None = None


class Example(BaseModel):
    call: str
    expected: str | None = None
    raises: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Example:
        if not is_expression(self.call):
            raise ValueError(f"call is not a valid Python expression: {self.call!r}")
        if (self.expected is None) == (self.raises is None):
            raise ValueError("exactly one of expected and raises must be set")
        if self.expected is not None and not is_expression(self.expected):
            raise ValueError(f"expected is not a valid Python expression: {self.expected!r}")
        if self.raises is not None and not self.raises.isidentifier():
            raise ValueError(f"raises must be an exception class name: {self.raises!r}")
        return self


class EdgeCase(BaseModel):
    description: str
    expected_behavior: str


class Spec(BaseModel):
    title: str
    summary: str
    function_name: str
    signature: str
    docstring: str
    params: list[Param]
    returns: str
    edge_cases: list[EdgeCase] = Field(min_length=3)
    examples: list[Example] = Field(min_length=3, max_length=10)
    assumptions: list[str] = Field(default_factory=list)
    allowed_imports: list[str] = Field(default_factory=list)

    @field_validator("function_name")
    @classmethod
    def _snake_case(cls, value: str) -> str:
        if not _SNAKE_CASE.match(value) or keyword.iskeyword(value):
            raise ValueError(f"function_name must be a snake_case Python name: {value!r}")
        return value

    @field_validator("allowed_imports")
    @classmethod
    def _module_names(cls, value: list[str]) -> list[str]:
        for name in value:
            if not all(part.isidentifier() for part in name.split(".")):
                raise ValueError(f"invalid module name: {name!r}")
        return value

    @model_validator(mode="after")
    def _contract(self) -> Spec:
        func = parse_signature(self.signature)
        if func.name != self.function_name:
            raise ValueError(
                f"name in signature ({func.name}) does not match function_name "
                f"({self.function_name})"
            )
        args = [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]
        missing = [a.arg for a in args if a.annotation is None]
        if missing:
            raise ValueError(f"parameters without type annotations: {missing}")
        if func.returns is None:
            raise ValueError("signature has no return type annotation")
        for i, example in enumerate(self.examples, start=1):
            if called_name(example.call) != self.function_name:
                raise ValueError(f"example {i} must be a `{self.function_name}(...)` call")
        return self


# --------------------------------------------------------------- Developer (§4.2)


class Dispute(BaseModel):
    test_file: TestFile
    test_name: str
    reason: str
    spec_quote: str


class CodeArtifact(BaseModel):
    code: str
    notes: str
    disputes: list[Dispute] = Field(default_factory=list)


# ---------------------------------------------------------------------- QA (§4.3)


class DisputeResolution(BaseModel):
    test_name: str
    accepted: bool
    reason: str


class TestArtifact(BaseModel):
    __test__: ClassVar[bool] = False  # keep pytest from collecting this class

    code: str
    coverage_map: dict[str, list[str]] = Field(default_factory=dict)
    dispute_resolutions: list[DisputeResolution] = Field(default_factory=list)


# ------------------------------------------------------------ Verification (§5.2)


class TestResult(BaseModel):
    __test__: ClassVar[bool] = False

    file: str
    name: str
    outcome: Literal["passed", "failed", "error", "skipped"]
    message: str | None = None

    @property
    def key(self) -> str:
        return result_key(self.file, self.name)


class VerifyReport(BaseModel):
    stage_failed: Stage | None = None
    failing_file: str | None = None
    diagnostics: str = ""
    tests: list[TestResult] = Field(default_factory=list)
    passed: int = 0
    failed: int = 0
    duration_s: float = 0.0
    style_warnings: list[str] = Field(default_factory=list)

    def failing_tests(self) -> list[TestResult]:
        return [t for t in self.tests if t.outcome in ("failed", "error")]


def result_key(file: str, name: str) -> str:
    """Unique id of a test together with its file: `test_solution.py::test_x`."""
    return f"{file}::{name}"
