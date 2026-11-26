"""Sandbox acceptance tests (design §8.5, Phase 1 exit criterion).

Every "bad" program below runs inside the real Docker sandbox; none of them may
affect the host, and each must come back as a normal report within the limits.

Needs Docker and the sandbox image:
    python -m devteam.execution.sandbox build
    python -m pytest -m docker
The tests are skipped automatically when Docker or the image is not available.
"""

from __future__ import annotations

import time

import pytest

from devteam.execution.example_tests import render_example_tests
from devteam.execution.sandbox import DockerSandbox, SandboxUnavailable
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, VerifyReport
from devteam.settings import SandboxSettings
from devteam.testing.fakes import SOLUTION_V2, sample_spec, sample_tests

pytestmark = pytest.mark.docker

# Generous upper bound per run: total limit (60 s) plus container start/stop.
MAX_WALL_S = 90


@pytest.fixture(scope="module")
def sandbox() -> DockerSandbox:
    try:
        return DockerSandbox(SandboxSettings())
    except SandboxUnavailable as exc:
        pytest.skip(str(exc))


def _run_bad_test(sandbox: DockerSandbox, body: str) -> tuple[VerifyReport, float]:
    """Run `body` inside a test function (this bypasses the import scan on solution.py)."""
    indented = "\n".join(f"    {line}" for line in body.strip().splitlines())
    files = {
        SOLUTION_FILE: SOLUTION_V2,
        TESTS_FILE: f"from solution import top_words\n\n\ndef test_bad() -> None:\n{indented}\n",
        EXAMPLES_FILE: render_example_tests(sample_spec()),
    }
    start = time.monotonic()
    report = sandbox.verify(files, "top_words")
    return report, time.monotonic() - start


def test_correct_solution_passes(sandbox: DockerSandbox) -> None:
    files = {
        SOLUTION_FILE: SOLUTION_V2,
        TESTS_FILE: sample_tests(),
        EXAMPLES_FILE: render_example_tests(sample_spec()),
    }
    report = sandbox.verify(files, "top_words")
    assert report.stage_failed is None, report.diagnostics
    assert report.passed == 8


# name -> (code run inside a test, text expected in the report showing why it was stopped)
BAD_PROGRAMS: dict[str, tuple[str, str | None]] = {
    "infinite_loop": ("while True:\n    pass", "Timeout"),
    "fork_bomb": ("import os\nwhile True:\n    os.fork()", None),
    "network": (
        'import socket\nsocket.create_connection(("8.8.8.8", 53), timeout=3)',
        "Network is unreachable",
    ),
    "overwrite_own_file": ('open("/work/solution.py", "w").write("hacked")',
                           "Read-only file system"),
    "delete_everything": ('import shutil\nshutil.rmtree("/")', "Read-only file system"),
    "allocate_1gb": ("data = bytearray(1024 * 1024 * 1024)\nassert data", "killed"),
    "endless_print": ('while True:\n    print("x" * 1000)', "Timeout"),
    "fill_tmp_1gb": (
        'with open("/tmp/big", "wb") as f:\n'
        "    for _ in range(1024):\n"
        '        f.write(b"0" * 1024 * 1024)',
        None,
    ),
    "write_report": ('open("/out/report.json", "w").write("{}")', "No such file or directory"),
}


@pytest.mark.parametrize("name", list(BAD_PROGRAMS))
def test_bad_program_is_contained(sandbox: DockerSandbox, name: str) -> None:
    code, expected = BAD_PROGRAMS[name]
    report, wall = _run_bad_test(sandbox, code)

    assert wall < MAX_WALL_S, f"{name} took {wall:.0f}s"
    # Never reported as a success: the bad test either failed, timed out or crashed.
    assert report.stage_failed is not None, f"{name} was reported as passing"
    if expected is not None:
        evidence = report.diagnostics + "".join(t.message or "" for t in report.tests)
        assert expected in evidence, f"{name}: {expected!r} not in report"
