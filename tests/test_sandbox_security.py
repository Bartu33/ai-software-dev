"""Sandbox acceptance tests (design §8.5, Phase 1 exit criterion).

Every "bad" program of `devteam.execution.demo.BAD_PROGRAMS` (also shown live by
`python -m devteam sandbox demo`) runs inside the real Docker sandbox; none of them may
affect the host, and each must come back as a normal report within the limits.

Needs Docker and the sandbox image:
    python -m devteam.execution.sandbox build
    python -m pytest -m docker
The tests are skipped automatically when Docker or the image is not available.
"""

from __future__ import annotations

import pytest

from devteam.execution.demo import BAD_PROGRAMS, MAX_WALL_S, run_program
from devteam.execution.example_tests import render_example_tests
from devteam.execution.sandbox import DockerSandbox, SandboxUnavailable
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.settings import SandboxSettings
from devteam.testing.fakes import SOLUTION_V2, sample_spec, sample_tests

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module")
def sandbox() -> DockerSandbox:
    try:
        return DockerSandbox(SandboxSettings())
    except SandboxUnavailable as exc:
        pytest.skip(str(exc))


def test_correct_solution_passes(sandbox: DockerSandbox) -> None:
    files = {
        SOLUTION_FILE: SOLUTION_V2,
        TESTS_FILE: sample_tests(),
        EXAMPLES_FILE: render_example_tests(sample_spec()),
    }
    report = sandbox.verify(files, "top_words")
    assert report.stage_failed is None, report.diagnostics
    assert report.passed == 8


@pytest.mark.parametrize("name", list(BAD_PROGRAMS))
def test_bad_program_is_contained(sandbox: DockerSandbox, name: str) -> None:
    result = run_program(sandbox, BAD_PROGRAMS[name])  # the same run as `sandbox demo`
    report = result.report

    assert result.wall_s < MAX_WALL_S, f"{name} took {result.wall_s:.0f}s"
    # Never reported as a success: the bad test either failed, timed out or crashed.
    assert report.stage_failed is not None, f"{name} was reported as passing"
    expected = BAD_PROGRAMS[name].evidence
    if expected is not None:
        evidence = report.diagnostics + "".join(t.message or "" for t in report.tests)
        assert expected in evidence, f"{name}: {expected!r} not in report"
    assert result.contained
