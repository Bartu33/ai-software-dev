"""Scripted fake agents and sandbox - Phase 2 (design §16).

Used to run every branch of the graph end to end without a real LLM or Docker.
Each fake returns the answers it was given, in order, and records its inputs;
tests inspect these records to check things like "did QA ever see the code?".
An unexpected extra call raises AssertionError.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from devteam.ports import AgentResult, DeveloperFixContext, QAFixContext
from devteam.schemas import (
    EXAMPLES_FILE,
    TESTS_FILE,
    CodeArtifact,
    EdgeCase,
    Example,
    Param,
    Spec,
    Stage,
    TestArtifact,
    TestResult,
    VerifyReport,
)


def _next[T](queue: list[T], what: str) -> T:
    if not queue:
        raise AssertionError(f"Unexpected call: no scripted answer left for {what}")
    return queue.pop(0)


@dataclass
class AnalystCall:
    request: str
    feedback: str | None
    previous: Spec | None
    forced_signature: str | None


@dataclass
class ScriptedAnalyst:
    specs: list[Spec]
    calls: list[AnalystCall] = field(default_factory=list)

    def analyze(
        self,
        request: str,
        *,
        feedback: str | None,
        previous: Spec | None,
        forced_signature: str | None,
    ) -> AgentResult[Spec]:
        self.calls.append(AnalystCall(request, feedback, previous, forced_signature))
        return AgentResult(_next(self.specs, "analyst"))


@dataclass
class ScriptedDeveloper:
    first: CodeArtifact
    fixes: list[CodeArtifact] = field(default_factory=list)
    write_calls: list[Spec] = field(default_factory=list)
    fix_calls: list[DeveloperFixContext] = field(default_factory=list)

    def write(self, spec: Spec) -> AgentResult[CodeArtifact]:
        self.write_calls.append(spec)
        return AgentResult(self.first)

    def fix(self, ctx: DeveloperFixContext) -> AgentResult[CodeArtifact]:
        self.fix_calls.append(ctx)
        return AgentResult(_next(self.fixes, "developer.fix"))


@dataclass
class ScriptedQA:
    first: TestArtifact
    fixes: list[TestArtifact] = field(default_factory=list)
    write_calls: list[Spec] = field(default_factory=list)
    fix_calls: list[QAFixContext] = field(default_factory=list)
    codes_seen: list[str | None] = field(default_factory=list)  # one per call (F-see)

    def write(self, spec: Spec, *, code: str | None = None) -> AgentResult[TestArtifact]:
        self.write_calls.append(spec)
        self.codes_seen.append(code)
        return AgentResult(self.first)

    def fix(self, ctx: QAFixContext, *, code: str | None = None) -> AgentResult[TestArtifact]:
        self.fix_calls.append(ctx)
        self.codes_seen.append(code)
        return AgentResult(_next(self.fixes, "qa.fix"))


@dataclass
class ScriptedSandbox:
    reports: list[VerifyReport]
    calls: list[dict[str, str]] = field(default_factory=list)

    def verify(self, files: Mapping[str, str], function_name: str) -> VerifyReport:
        self.calls.append(dict(files))
        return _next(self.reports, "sandbox.verify")


# ------------------------------------------------------------------ sample data


def sample_spec(**overrides: object) -> Spec:
    data: dict[str, object] = {
        "title": "Most frequent words",
        "summary": "Returns the k most frequent words in a text together with their counts.",
        "function_name": "top_words",
        "signature": "def top_words(text: str, k: int = 5) -> list[tuple[str, int]]",
        "docstring": "Return the k most frequent words with their counts.",
        "params": [
            Param(name="text", type="str", description="Input text"),
            Param(name="k", type="int", description="Number of words", constraints=">= 0"),
        ],
        "returns": "(word, count) pairs, sorted by count descending, ties broken alphabetically",
        "edge_cases": [
            EdgeCase(description="empty text", expected_behavior="returns an empty list"),
            EdgeCase(description="negative k", expected_behavior="raises ValueError"),
            EdgeCase(description="equal counts", expected_behavior="sorted alphabetically"),
        ],
        "examples": [
            Example(call="top_words('a b a', 1)", expected="[('a', 2)]"),
            Example(call="top_words('', 3)", expected="[]"),
            Example(call="top_words('x', -1)", raises="ValueError"),
        ],
        "assumptions": ["Matching is case-insensitive."],
        "allowed_imports": ["collections"],
    }
    data.update(overrides)
    return Spec.model_validate(data)


SOLUTION_V1 = '''from collections import Counter


def top_words(text: str, k: int = 5) -> list[tuple[str, int]]:
    counts = Counter(text.lower().split())
    return counts.most_common(k)
'''

SOLUTION_V2 = '''from collections import Counter


def top_words(text: str, k: int = 5) -> list[tuple[str, int]]:
    if k < 0:
        raise ValueError("k must be >= 0")
    counts = Counter(text.lower().split())
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
'''


def sample_tests(n: int = 5, *, variant: str = "") -> str:
    assertion = f"assert top_words('a', 1) == [('a', 1)]  {variant}".rstrip()
    body = "\n\n".join(
        f"def test_case_{i}() -> None:\n    {assertion}" for i in range(1, n + 1)
    )
    return f"from solution import top_words\n\n\n{body}\n"


def sample_test_artifact(
    spec: Spec | None = None, *, n: int = 5, variant: str = ""
) -> TestArtifact:
    spec = spec or sample_spec()
    return TestArtifact(
        code=sample_tests(n, variant=variant),
        coverage_map={e.description: [f"test_case_{i + 1}"] for i, e in enumerate(spec.edge_cases)},
    )


def make_report(
    *,
    examples: int = 3,
    own: int = 5,
    failing: Iterable[tuple[str, str]] = (),
    stage: Stage | None = None,
    failing_file: str | None = None,
    diagnostics: str = "",
) -> VerifyReport:
    """Fake verification report.

    The (file, test name) pairs in `failing` fail; every other test passes.
    For static stages (syntax, lint, ...) and collection errors the test list is empty.
    """
    failed_keys = set(failing)
    tests: list[TestResult] = []
    if stage in (None, "tests"):
        names: Sequence[tuple[str, str]] = [
            *((EXAMPLES_FILE, f"test_example_{i}") for i in range(1, examples + 1)),
            *((TESTS_FILE, f"test_case_{i}") for i in range(1, own + 1)),
        ]
        for file, name in names:
            failed = (file, name) in failed_keys
            tests.append(TestResult(file=file, name=name,
                                    outcome="failed" if failed else "passed",
                                    message="AssertionError" if failed else None))
    n_failed = sum(t.outcome == "failed" for t in tests)
    if stage is None and n_failed:
        stage = "tests"
    return VerifyReport(
        stage_failed=stage,
        failing_file=failing_file,
        diagnostics=diagnostics,
        tests=tests,
        passed=len(tests) - n_failed,
        failed=n_failed,
        duration_s=0.1,
    )
