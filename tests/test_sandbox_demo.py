"""`python -m devteam sandbox demo` (design §18 step 3) with a fake sandbox, no Docker."""

from __future__ import annotations

import ast
from collections.abc import Mapping

import pytest

from devteam.execution import demo
from devteam.schemas import TESTS_FILE, TestResult, VerifyReport


class FakeSandbox:
    def __init__(self, report: VerifyReport) -> None:
        self.report = report
        self.calls: list[tuple[dict[str, str], str]] = []

    def verify(self, files: Mapping[str, str], function_name: str) -> VerifyReport:
        self.calls.append((dict(files), function_name))
        return self.report


def failed(message: str) -> VerifyReport:
    return VerifyReport(stage_failed="tests", failed=1, tests=[
        TestResult(file=TESTS_FILE, name="test_bad", outcome="failed", message=message)])


@pytest.mark.parametrize("name", list(demo.BAD_PROGRAMS))
def test_every_bad_program_becomes_a_valid_test_file(name: str) -> None:
    files = demo.bad_files(demo.BAD_PROGRAMS[name].code)
    tree = ast.parse(files[TESTS_FILE])
    assert [n.name for n in tree.body if isinstance(n, ast.FunctionDef)] == ["test_bad"]


def test_a_stopped_program_with_its_evidence_is_contained() -> None:
    sandbox = FakeSandbox(failed("OSError: [Errno 101] Network is unreachable"))
    result = demo.run_program(sandbox, demo.BAD_PROGRAMS["network"])
    assert result.contained
    assert result.evidence_line == "OSError: [Errno 101] Network is unreachable"
    files, function = sandbox.calls[0]
    assert function == "top_words" and "socket.create_connection" in files[TESTS_FILE]


def test_a_passing_report_or_missing_evidence_is_not_contained() -> None:
    program = demo.BAD_PROGRAMS["network"]
    assert not demo.run_program(FakeSandbox(VerifyReport(passed=9)), program).contained
    assert not demo.run_program(FakeSandbox(failed("AssertionError")), program).contained
    # A program without evidence text only has to be stopped.
    assert demo.run_program(FakeSandbox(failed("")), demo.BAD_PROGRAMS["fork_bomb"]).contained


def test_too_slow_is_not_contained() -> None:
    times = iter([0.0, demo.MAX_WALL_S + 1])
    result = demo.run_program(FakeSandbox(failed("Timeout")), demo.BAD_PROGRAMS["infinite_loop"],
                              clock=lambda: next(times))
    assert not result.contained


def test_run_demo_prints_each_program_and_a_summary() -> None:
    lines: list[str] = []
    results = demo.run_demo(FakeSandbox(failed("Timeout after 5 s")),
                            ["infinite_loop", "network"], out=lines.append)
    text = "\n".join(lines)
    assert "[1/2] infinite_loop: tries to loop forever" in text
    assert "while True:" in text and "CONTAINED" in text and "NOT CONTAINED" in text
    assert "1/2 contained" in text
    assert [r.contained for r in results] == [True, False]


def test_unknown_program_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        demo.main(["nope"])
    assert exc.value.code == 2 and "unknown program(s): nope" in capsys.readouterr().err


def test_main_without_docker_prints_one_line(monkeypatch: pytest.MonkeyPatch,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    from devteam.execution import sandbox

    def unavailable(*args: object, **kwargs: object) -> None:
        raise sandbox.SandboxUnavailable("Cannot reach Docker.")

    monkeypatch.setattr(sandbox, "DockerSandbox", unavailable)
    assert demo.main([]) == 1
    assert capsys.readouterr().err.strip() == "Error: Cannot reach Docker."


def test_main_runs_the_default_programs(monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    from devteam.execution import sandbox

    fake = FakeSandbox(failed("Timeout / Network is unreachable / Read-only file system"))
    monkeypatch.setattr(sandbox, "DockerSandbox", lambda *a, **k: fake)
    assert demo.main([]) == 0
    assert len(fake.calls) == len(demo.DEFAULT_PROGRAMS)
    assert "3/3 contained" in capsys.readouterr().out
