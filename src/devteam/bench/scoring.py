"""Scoring a finished run against a benchmark task (design §9.5, §15.1).

- Hidden tests: the run's `solution.py` and the task's `hidden_test.py`, alone, in a fresh
  sandbox container (the system never sees these tests). Score: passed / total, where the
  total is the number of hidden tests the reference solution passes, so a solution that
  does not even import scores 0 of the real total.
- Mutants (QA tournament): QA's `test_solution.py` first runs against `reference.py`. If it
  fails there, the tests are wrong and no mutant score is given. Otherwise it runs against
  every mutant, each in its own container; a mutant is caught when at least one test fails
  or times out. A mutant stopped before any test runs (syntax error, banned import, crash
  on import) is "invalid": the tests had no chance to catch it, so it is left out of the
  score, and `check_task` reports it as a broken task.

Every file under test is copied in as `solution.py`, the module the tests import. All
runs use the sandbox's tests-only mode: no lint or type stage, only test_solution.py.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from devteam.bench.tasks import Task
from devteam.execution.sandbox import DockerSandbox, SubprocessSandbox
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, VerifyReport
from devteam.settings import Settings


class BenchSandbox(Protocol):
    def verify(
        self, files: Mapping[str, str], function_name: str, *, tests_only: bool = ...
    ) -> VerifyReport: ...


def make_bench_sandbox(settings: Settings) -> BenchSandbox:
    if settings.sandbox.backend == "subprocess":
        return SubprocessSandbox(settings.sandbox, settings.policy)
    return DockerSandbox(settings.sandbox, settings.policy)


def run_tests(sandbox: BenchSandbox, task: Task, solution: str, tests: str) -> VerifyReport:
    files = {SOLUTION_FILE: solution, TESTS_FILE: tests, EXAMPLES_FILE: ""}
    return sandbox.verify(files, task.function_name, tests_only=True)


def failure(report: VerifyReport) -> str:
    """Short reason a report is not a clean pass ("" if it is)."""
    if report.stage_failed is None and report.failed == 0 and report.passed > 0:
        return ""
    if report.stage_failed in (None, "tests"):
        names = [t.name for t in report.failing_tests()][:5]
        return f"{report.failed} failing: {', '.join(names)}" if names else "no tests ran"
    return f"stage {report.stage_failed}: {' '.join(report.diagnostics.split())[:200]}"


# A mutant must reach the tests to be judged by them (see the module docstring).
TEST_STAGES = (None, "tests", "timeout")


def mutant_problem(report: VerifyReport) -> str:
    """Why a mutant never reached the tests ("" if it did)."""
    if report.stage_failed in TEST_STAGES:
        return ""
    return f"stage {report.stage_failed}: {' '.join(report.diagnostics.split())[:200]}"


@dataclass(frozen=True)
class HiddenResult:
    passed: int
    total: int
    detail: str = ""  # why it is not a full pass

    @property
    def rate(self) -> float:
        return self.passed / self.total if self.total else 0.0


def reference_total(sandbox: BenchSandbox, task: Task) -> int:
    """Number of hidden tests; raises ValueError if the reference does not pass them all."""
    report = run_tests(sandbox, task, task.reference, task.hidden_test)
    problem = failure(report)
    if problem:
        raise ValueError(f"{task.id}: reference.py fails hidden_test.py ({problem})")
    return report.passed


def run_hidden(sandbox: BenchSandbox, task: Task, code: str, total: int) -> HiddenResult:
    if not code.strip():
        return HiddenResult(0, total, "the run produced no code")
    report = run_tests(sandbox, task, code, task.hidden_test)
    return HiddenResult(report.passed, max(total, report.passed + report.failed),
                        failure(report))


@dataclass(frozen=True)
class MutantResult:
    reference_ok: bool
    detail: str = ""  # why the tests fail on the reference
    caught: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)  # never reached the tests; not scored

    @property
    def total(self) -> int:
        return len(self.caught) + len(self.missed)

    @property
    def rate(self) -> float | None:
        """Caught / total; None when the tests fail on the reference (no valid score)."""
        if not self.reference_ok or not self.total:
            return None
        return len(self.caught) / self.total


def run_mutants(sandbox: BenchSandbox, task: Task, tests: str) -> MutantResult:
    if not tests.strip():
        return MutantResult(False, "the run produced no tests")
    problem = failure(run_tests(sandbox, task, task.reference, tests))
    if problem:
        return MutantResult(False, problem)
    caught: list[str] = []
    missed: list[str] = []
    invalid: list[str] = []
    for name, code in task.mutants.items():
        report = run_tests(sandbox, task, code, tests)
        if mutant_problem(report):
            invalid.append(name)
        elif report.stage_failed is not None or report.failed:
            caught.append(name)
        else:
            missed.append(name)
    detail = f"invalid mutants (not scored): {', '.join(invalid)}" if invalid else ""
    return MutantResult(True, detail, caught=caught, missed=missed, invalid=invalid)


def check_task(sandbox: BenchSandbox, task: Task) -> list[str]:
    """The Phase 6a exit criterion for one task: the reference passes every hidden test
    and every mutant fails at least one."""
    try:
        reference_total(sandbox, task)
    except ValueError as exc:
        return [str(exc)]
    problems = []
    if not task.mutants:
        problems.append("no mutants")
    for name, code in task.mutants.items():
        report = run_tests(sandbox, task, code, task.hidden_test)
        if problem := mutant_problem(report):
            problems.append(f"mutants/{name} never reaches the tests ({problem})")
        elif report.stage_failed is None and report.failed == 0:
            problems.append(f"mutants/{name} passes every hidden test")
    return problems
