"""Runner stages end to end, through the subprocess sandbox (no Docker needed).

These use the real ruff, mypy, pytest and pytest-timeout from the development
environment, so they check that the runner classifies real tool output correctly.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from devteam.execution.example_tests import render_example_tests
from devteam.execution.sandbox import SubprocessSandbox
from devteam.routing import route_failure
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, VerifyReport
from devteam.settings import SandboxSettings
from devteam.testing.fakes import SOLUTION_V1, SOLUTION_V2, sample_spec, sample_tests

FN = "top_words"
SIGNATURE = "def top_words(text: str, k: int = 5) -> list[tuple[str, int]]:"


def _ruff_runs() -> bool:
    # On Windows, Smart App Control may block the ruff.exe binary that `python -m ruff` starts.
    try:
        result = subprocess.run([sys.executable, "-m", "ruff", "--version"],
                                capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


@pytest.fixture(scope="module")
def sandbox() -> SubprocessSandbox:
    if not _ruff_runs():
        pytest.skip("ruff cannot run on this machine (blocked or not installed)")
    return SubprocessSandbox(SandboxSettings(backend="subprocess", total_timeout_s=40,
                                             per_test_timeout_s=2))


def _files(**overrides: str) -> dict[str, str]:
    files = {
        SOLUTION_FILE: SOLUTION_V2,
        TESTS_FILE: sample_tests(),
        EXAMPLES_FILE: render_example_tests(sample_spec()),
    }
    files.update({k.replace("__", "."): v for k, v in overrides.items()})
    return files


def _verify(sandbox: SubprocessSandbox, **overrides: str) -> VerifyReport:
    return sandbox.verify(_files(**overrides), FN)


def test_correct_solution_passes(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox)
    assert report.stage_failed is None, report.diagnostics
    assert (report.passed, report.failed) == (8, 0)
    assert {t.file for t in report.tests} == {TESTS_FILE, EXAMPLES_FILE}


def test_failing_example(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, solution__py=SOLUTION_V1)
    assert report.stage_failed == "tests"
    assert [t.key for t in report.failing_tests()] == [f"{EXAMPLES_FILE}::test_example_3"]
    assert route_failure(report, FN) == "developer_fix"


def test_syntax_error(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, test_solution__py="def test_x(:\n    pass\n")
    assert (report.stage_failed, report.failing_file) == ("syntax", TESTS_FILE)
    assert route_failure(report, FN) == "qa_fix"


def test_banned_import(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, solution__py="import subprocess\n" + SOLUTION_V2)
    assert (report.stage_failed, report.failing_file) == ("imports", SOLUTION_FILE)
    assert "subprocess" in report.diagnostics


def test_non_stdlib_import(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, solution__py="import numpy\n" + SOLUTION_V2)
    assert report.stage_failed == "imports"
    assert "not in the standard library" in report.diagnostics


def test_undefined_name_in_tests(sandbox: SubprocessSandbox) -> None:
    tests = "from solution import top_words\n\n\ndef test_a() -> None:\n    assert helper()\n"
    report = _verify(sandbox, test_solution__py=tests)
    assert (report.stage_failed, report.failing_file) == ("lint", TESTS_FILE)
    assert "F821" in report.diagnostics
    assert route_failure(report, FN) == "qa_fix"


def test_unused_import_does_not_block(sandbox: SubprocessSandbox) -> None:
    tests = "import pytest\n" + sample_tests()  # F401 is style, not a blocking error
    report = _verify(sandbox, test_solution__py=tests)
    assert report.stage_failed is None, report.diagnostics


def test_missing_type_annotation(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, solution__py=SOLUTION_V2.replace("k: int = 5", "k = 5"))
    assert (report.stage_failed, report.failing_file) == ("types", SOLUTION_FILE)


def test_contract_violation_is_a_collection_error(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, solution__py="def other(text: str) -> int:\n    return 1\n")
    assert report.stage_failed == "collection"
    assert "cannot import name 'top_words'" in report.diagnostics
    assert route_failure(report, FN) == "developer_fix"


def test_empty_test_file_goes_to_qa(sandbox: SubprocessSandbox) -> None:
    report = _verify(sandbox, test_solution__py="from solution import top_words\n")
    assert (report.stage_failed, report.failing_file) == ("collection", TESTS_FILE)
    assert route_failure(report, FN) == "qa_fix"


def test_slow_test_is_reported_as_timeout(sandbox: SubprocessSandbox) -> None:
    solution = f"{SIGNATURE}\n    while True:\n        pass\n"
    report = _verify(sandbox, solution__py=solution,
                     test_solution__py=sample_tests(1))
    assert report.stage_failed == "timeout"
    assert route_failure(report, FN) == "developer_fix"


def test_secrets_are_not_passed_to_the_code(
    sandbox: SubprocessSandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MISTRAL_API_KEY", "secret-value")
    tests = (
        "import sys\nfrom solution import top_words\n\n\n"
        "def test_env() -> None:\n"
        "    import os\n"
        "    assert 'MISTRAL_API_KEY' not in os.environ\n"
    )
    report = _verify(sandbox, test_solution__py=tests)
    assert report.stage_failed is None, report.diagnostics


def test_tests_only_skips_static_stages_and_the_examples_file(
    sandbox: SubprocessSandbox,
) -> None:
    # Untyped code fails the types stage normally; in tests-only mode only behavior counts.
    untyped = "def top_words(text, k=5):\n    return [('a', 1)]\n"
    files = _files(solution__py=untyped, test_examples__py="")
    assert sandbox.verify(files, FN).stage_failed in ("types", "collection")
    report = sandbox.verify(files, FN, tests_only=True)
    assert report.stage_failed is None, report.diagnostics
    assert (report.passed, report.failed) == (5, 0)
    assert {t.file for t in report.tests} == {TESTS_FILE}
