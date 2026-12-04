"""Benchmark run over the configurations (Phase 6b): run loop, resume, stop, rows, summary.

The loop tests use scripted configurations (plain functions that return a final state);
one test runs configuration F through the real graph with the scripted Phase 2 agents.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from devteam.agents.baseline import BaselineDeveloper
from devteam.agents.solo import SoloArtifact, SoloDeveloper
from devteam.bench.run import (
    CONFIGS,
    Bench,
    RunTask,
    build_configs,
    done_rows,
    format_summary,
    full_system,
    main,
    qa_sees_code,
    read_rows,
    single_call,
    solo_loop,
    summarize,
    without_examples,
)
from devteam.bench.tasks import Task, load_task
from devteam.execution.example_tests import PLACEHOLDER
from devteam.execution.sandbox import SubprocessSandbox
from devteam.ports import Deps
from devteam.schemas import (
    EXAMPLES_FILE,
    SOLUTION_FILE,
    TESTS_FILE,
    CodeArtifact,
    TestResult,
    VerifyReport,
)
from devteam.settings import load_settings
from devteam.testing.fakes import (
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    make_report,
    sample_spec,
    sample_test_artifact,
)
from tests.agent_fakes import MODELS, Team, agent_settings, bad, ok

CLAMP = Path(__file__).parent / "fixtures" / "bench_tasks" / "001_clamp"
GOOD = "def clamp(value: int, low: int, high: int) -> int:\n    return max(low, min(value, high))\n"
BAD = "def clamp(value: int, low: int, high: int) -> int:\n    return value\n"


@pytest.fixture
def task() -> Task:
    return load_task(CLAMP)


def _report(passed: int, failed: int = 0) -> VerifyReport:
    tests = [TestResult(file=TESTS_FILE, name=f"t{i}", outcome="passed") for i in range(passed)]
    tests += [TestResult(file=TESTS_FILE, name=f"f{i}", outcome="failed") for i in range(failed)]
    return VerifyReport(stage_failed="tests" if failed else None, tests=tests, passed=passed,
                        failed=failed)


class Scoring:
    """Hidden-test sandbox: the reference and GOOD pass all 7, BAD passes 5 of 7."""

    def __init__(self, task: Task) -> None:
        self.task = task
        self.calls = 0

    def verify(self, files: Mapping[str, str], function_name: str, *,
               tests_only: bool = False) -> VerifyReport:
        assert tests_only and files[TESTS_FILE] == self.task.hidden_test
        self.calls += 1
        return _report(5, 2) if files[SOLUTION_FILE] == BAD else _report(7)


def outcome(code: str, status: str = "passed", reason: str = "all_passed",
            **extra: Any) -> RunTask:
    calls: list[str] = []

    def run(task: Task) -> Mapping[str, Any]:
        calls.append(task.id)
        return {"status": status, "outcome_reason": reason, "attempt": 1,
                "final": {"code": code, "tests": "", "label": "5/5 tests passed"},
                "usage": [{"node": "developer_write", "model": "groq:m", "input_tokens": 100,
                           "output_tokens": 50, "latency_s": 1.0}],
                "aborts": [], "contested_tests": [], "run_id": f"r{len(calls)}", **extra}

    run.calls = calls  # type: ignore[attr-defined]
    return run


def bench(tmp_path: Path, task: Task, configs: Mapping[str, RunTask]) -> Bench:
    return Bench(configs, [task], Scoring(task), csv_path=tmp_path / "results" / "bench.csv",
                 clock=iter(range(0, 1000, 5)).__next__)


def test_one_row_per_config_task_and_rep(tmp_path: Path, task: Task) -> None:
    b = bench(tmp_path, task, {"F": outcome(GOOD), "X": outcome(BAD)})
    report = b.run(reps=2)
    assert (report.written, report.already_done, report.stopped) == (4, 0, None)
    rows = read_rows(b.csv_path)
    # repetition by repetition, every configuration on the same task in turn
    assert [(r["config"], r["rep"]) for r in rows] == [("F", "1"), ("X", "1"), ("F", "2"),
                                                       ("X", "2")]
    good, bad = rows[0], rows[1]
    assert (good["hidden_passed"], good["hidden_total"], good["hidden_rate"]) == ("7", "7",
                                                                                 "1.000")
    assert (bad["hidden_passed"], bad["hidden_rate"]) == ("5", "0.714")
    assert good["own_passed"] == "1" and good["own_label"] == "5/5 tests passed"
    assert (good["difficulty"], good["category"]) == ("easy", task.meta.category)
    assert (good["tokens"], good["calls"], good["duration_s"]) == ("150", "1", "5.0")
    assert good["models"] == "developer_write=groq:m" and good["run_id"] == "r1"


def test_a_second_call_continues_where_it_stopped(tmp_path: Path, task: Task) -> None:
    run = outcome(GOOD)
    b = bench(tmp_path, task, {"F": run})
    b.run(reps=1)
    report = b.run(reps=3)
    assert (report.written, report.already_done) == (2, 1)
    assert done_rows(b.csv_path) == {("F", task.id, 1), ("F", task.id, 2), ("F", task.id, 3)}
    assert len(run.calls) == 3  # type: ignore[attr-defined]


def test_a_transient_model_failure_stops_without_a_row(tmp_path: Path, task: Task) -> None:
    abort = {"node": "developer_write", "reason": "all_models_failed",
             "message": "429 Too Many Requests", "transient": True}
    b = bench(tmp_path, task, {"F": outcome("", "aborted", "all_models_failed",
                                            aborts=[abort])})
    report = b.run(reps=2)
    assert report.written == 0 and report.stopped is not None
    assert "429" in report.stopped and "rep 1" in report.stopped
    assert not b.csv_path.exists()


def test_a_lasting_failure_is_a_scored_row(tmp_path: Path, task: Task) -> None:
    abort = {"node": "qa_write", "reason": "invalid_agent_output",
             "message": "still invalid\nafter repair"}
    b = bench(tmp_path, task, {"F": outcome("", "aborted", "invalid_agent_output",
                                            aborts=[abort])})
    assert b.run(reps=1).written == 1
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["own_passed"], row["hidden_passed"]) == ("aborted", "0", "0")
    assert row["hidden_detail"] == "the run produced no code"
    assert (row["abort_node"], row["abort_message"]) == ("qa_write",
                                                         "still invalid after repair")


def test_the_reference_is_run_once_per_task(tmp_path: Path, task: Task) -> None:
    b = bench(tmp_path, task, {"F": outcome(GOOD)})
    b.run(reps=3)
    assert b.sandbox.calls == 1 + 3  # type: ignore[attr-defined]


def _row(config: str, task: str, rep: int, rate: float, own: int | str = 1, **extra: Any
         ) -> dict[str, str]:
    row = {"config": config, "task": task, "rep": str(rep), "hidden_rate": f"{rate:.3f}",
           "own_passed": str(own), "status": "passed" if own else "failed",
           "fix_rounds": "0", "duration_s": "10", "tokens": "7000"}
    row.update({k: str(v) for k, v in extra.items()})
    return row


def test_summary_mean_std_and_self_deception() -> None:
    rows = [
        _row("F", "001", 1, 1.0), _row("F", "002", 1, 0.5),            # rep 1: 1 of 2
        _row("F", "001", 2, 1.0), _row("F", "002", 2, 1.0),            # rep 2: 2 of 2
        _row("B0", "001", 1, 0.0, own=0, status="aborted"),
    ]
    f, b0 = summarize(rows)
    assert (f.config, f.runs, f.reps) == ("F", 4, 2)
    assert f.hidden_pass[0] == pytest.approx(0.75)
    assert f.hidden_pass[1] == pytest.approx(0.3536, abs=1e-3)
    assert f.own_pass == 1.0
    assert f.self_deception == pytest.approx(0.25)  # 1 of 4 claimed passes fails a hidden test
    assert (b0.own_pass, b0.self_deception, b0.aborted) == (0.0, 0.0, 1)

    unverified = summarize([_row("B0", "001", 1, 1.0, own="", status="unverified"),
                            _row("B0", "002", 1, 0.0, own="", status="unverified")])[0]
    assert (unverified.own_pass, unverified.self_deception) == (None, None)
    assert unverified.hidden_pass[0] == 0.5
    line = format_summary([unverified]).splitlines()[-1].split()
    assert line[:4] == ["B0", "2", "1", "0"] and line[8:10] == ["-", "-"]
    assert [s.config for s in summarize(rows, ["B0"])] == ["B0"]
    text = format_summary([f, b0])
    assert "75% ± 35" in text and "self-deception" in text


def test_only_implemented_configs_can_be_built(task: Task) -> None:
    built: list[str] = []

    def builder(name: str) -> Any:
        def build() -> RunTask:
            built.append(name)
            return outcome(GOOD)
        return build

    builders = {"B0": builder("B0"), "F": builder("F")}
    assert list(build_configs(["F", "B0", "F"], builders)) == ["F", "B0"]
    assert built == ["F", "B0"]
    with pytest.raises(ValueError, match="unknown configuration: X"):
        build_configs(["X"], builders)
    assert list(CONFIGS) == ["B0", "B1", "F", "F-noex", "F-see"]  # every one of §15.2


def test_summary_only_needs_no_keys_or_sandbox(tmp_path: Path, task: Task,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    b = bench(tmp_path, task, {"F": outcome(GOOD)})
    b.run(reps=1)
    assert main(["--summary", "--out", str(b.csv_path)]) == 0
    assert "hidden pass" in capsys.readouterr().out


def test_full_system_runs_the_graph_in_benchmark_mode(tmp_path: Path, task: Task) -> None:
    settings = agent_settings()
    spec = sample_spec()
    analyst = ScriptedAnalyst([spec])
    deps = Deps(analyst, ScriptedDeveloper(CodeArtifact(code=GOOD, notes="")),
                ScriptedQA(sample_test_artifact(spec)), ScriptedSandbox([make_report()]),
                settings)
    b = bench(tmp_path, task, {"F": full_system(deps)})
    assert b.run(reps=1).written == 1
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"], row["own_passed"]) == ("passed",
                                                                         "all_passed", "1")
    assert row["hidden_rate"] == "1.000" and row["run_id"]
    # benchmark mode: the task's signature is forced on the Analyst, no spec approval
    assert analyst.calls[0].forced_signature == task.meta.signature


# --- B0: single call ------------------------------------------------------------------


def baseline(*script: Any) -> tuple[BaselineDeveloper, Any]:
    team = Team(developer=list(script))
    return BaselineDeveloper(team.factory, team.runs), team.model("developer")


def test_b0_is_one_developer_call_with_request_and_signature(tmp_path: Path,
                                                             task: Task) -> None:
    agent, model = baseline(ok(CodeArtifact(code=GOOD, notes="clamps")))
    b = bench(tmp_path, task, {"B0": single_call(agent)})
    assert b.run(reps=1).written == 1
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"], row["own_passed"]) == ("unverified",
                                                                         "single_call", "")
    assert (row["hidden_rate"], row["calls"], row["fix_rounds"]) == ("1.000", "1", "0")
    assert row["models"] == f"developer={MODELS['developer']}" and row["run_id"]
    [sent] = model.inputs
    text = "\n".join(str(m.content) for m in sent)
    assert task.meta.request in text and task.meta.signature in text
    # nothing of the full system: no spec, no tests
    assert "Specification" not in text and "test_" not in text


def test_b0_unusable_answer_gets_one_repair_call(tmp_path: Path, task: Task) -> None:
    wrong_name = "def clip(value: int, low: int, high: int) -> int:\n    return value\n"
    agent, model = baseline(ok(CodeArtifact(code=wrong_name, notes="")),
                            ok(CodeArtifact(code=BAD, notes="")))
    b = bench(tmp_path, task, {"B0": single_call(agent)})
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["calls"], row["hidden_passed"]) == ("2", "5")  # repaired, still buggy
    assert "must define `def clamp" in str(model.inputs[1][-1].content)


def test_b0_invalid_answer_after_the_repair_is_a_scored_abort(tmp_path: Path,
                                                              task: Task) -> None:
    agent, _ = baseline(bad(), bad())
    b = bench(tmp_path, task, {"B0": single_call(agent)})
    assert b.run(reps=1).written == 1
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"]) == ("aborted", "invalid_agent_output")
    assert (row["abort_node"], row["hidden_passed"], row["own_passed"]) == ("baseline", "0", "")
    assert row["calls"] == "2"


def test_b0_transient_failure_stops_the_bench(tmp_path: Path, task: Task) -> None:
    error = RuntimeError("429 Too Many Requests")
    agent, _ = baseline(*[error] * 10)
    b = bench(tmp_path, task, {"B0": single_call(agent)})
    report = b.run(reps=1)
    assert report.written == 0 and report.stopped is not None
    assert not b.csv_path.exists()


# --- B1: single agent, code + tests + fix loop ----------------------------------------

SOLO_TESTS = ("from solution import clamp\n\n\n"
              "def test_inside() -> None:\n    assert clamp(5, 0, 9) == 5\n")


def own(passed: int, failing: tuple[str, ...] = (), stage: str | None = None) -> VerifyReport:
    tests = [TestResult(file=EXAMPLES_FILE, name="test_no_example_tests", outcome="passed")]
    tests += [TestResult(file=TESTS_FILE, name=f"test_ok_{i}", outcome="passed")
              for i in range(passed)]
    tests += [TestResult(file=TESTS_FILE, name=n, outcome="failed", message="AssertionError")
              for n in failing]
    if stage not in (None, "tests"):
        tests = []
    return VerifyReport.model_validate({
        "stage_failed": stage or ("tests" if failing else None),
        "tests": tests, "passed": sum(t.outcome == "passed" for t in tests),
        "failed": len(failing)})


class LoopSandbox(Scoring):
    """The loop's own verifications come from a script; hidden scoring as in `Scoring`."""

    def __init__(self, task: Task, reports: list[VerifyReport]) -> None:
        super().__init__(task)
        self.reports = reports
        self.loop_calls: list[dict[str, str]] = []

    def verify(self, files: Mapping[str, str], function_name: str, *,
               tests_only: bool = False) -> VerifyReport:
        if tests_only:
            return super().verify(files, function_name, tests_only=True)
        self.loop_calls.append(dict(files))
        return self.reports.pop(0)


def solo(tmp_path: Path, task: Task, reports: list[VerifyReport], *script: Any,
         **workflow: Any) -> tuple[Bench, LoopSandbox, Any]:
    team = Team(settings=agent_settings(**workflow), developer=list(script))
    sandbox = LoopSandbox(task, reports)
    agent = SoloDeveloper(team.factory, team.runs)
    b = Bench({"B1": solo_loop(agent, sandbox, team.settings)}, [task], sandbox,
              csv_path=tmp_path / "bench.csv", clock=iter(range(0, 1000, 5)).__next__)
    return b, sandbox, team.model("developer")


def art(code: str, tests: str = SOLO_TESTS) -> dict[str, Any]:
    return ok(SoloArtifact(code=code, tests=tests, notes=""))


def test_b1_passes_first_time(tmp_path: Path, task: Task) -> None:
    b, sandbox, model = solo(tmp_path, task, [own(3)], art(GOOD))
    assert b.run(reps=1).written == 1
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"], row["own_passed"]) == ("passed",
                                                                         "all_passed", "1")
    assert (row["fix_rounds"], row["calls"], row["hidden_rate"]) == ("0", "1", "1.000")
    assert row["own_label"] == "3/3 tests passed"
    [files] = sandbox.loop_calls
    assert files[SOLUTION_FILE] == GOOD and files[TESTS_FILE] == SOLO_TESTS
    assert "def test_no_example_tests" in files[EXAMPLES_FILE]
    [sent] = model.inputs
    text = "\n".join(str(m.content) for m in sent)
    assert task.meta.request in text and task.meta.signature in text


def test_b1_fixes_from_the_full_report(tmp_path: Path, task: Task) -> None:
    b, _, model = solo(tmp_path, task, [own(2, ("test_upper",)), own(3)],
                       art(BAD), art(GOOD))
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["fix_rounds"], row["calls"]) == ("passed", "1", "2")
    fix_text = "\n".join(str(m.content) for m in model.inputs[1])
    assert "test_upper" in fix_text and BAD in fix_text and SOLO_TESTS in fix_text
    assert "attempt 0: tests; failing: test_upper" in fix_text


def test_b1_keeps_the_best_attempt_after_max_attempts(tmp_path: Path, task: Task) -> None:
    other = BAD.replace("return value", "return low")
    reports = [own(2, ("a",)), own(1, ("a", "b")), own(0, stage="lint"), own(1, ("a", "c"))]
    b, sandbox, _ = solo(tmp_path, task, reports, art(BAD), art(other), art(other + "\n"),
                         art(other + "\n\n"), max_attempts=3)
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"], row["fix_rounds"]) == ("failed",
                                                                         "max_attempts", "3")
    assert row["own_passed"] == "0" and row["own_label"] == "2/3 tests passed"
    assert row["hidden_passed"] == "5"  # the kept first draft is BAD
    assert len(sandbox.loop_calls) == 4


def test_b1_stops_on_stagnation(tmp_path: Path, task: Task) -> None:
    b, sandbox, _ = solo(tmp_path, task, [own(2, ("a",)), own(2, ("a",))],
                         art(BAD), art(BAD))
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"], row["fix_rounds"]) == ("failed",
                                                                         "stagnation", "1")
    assert len(sandbox.loop_calls) == 2


def test_b1_abort_in_a_fix_round_scores_the_best_attempt(tmp_path: Path, task: Task) -> None:
    b, _, _ = solo(tmp_path, task, [own(2, ("a",))], art(BAD), bad(), bad())
    assert b.run(reps=1).written == 1
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["outcome_reason"]) == ("aborted", "invalid_agent_output")
    assert (row["abort_node"], row["fix_rounds"], row["hidden_passed"]) == ("solo_fix", "1",
                                                                           "5")
    assert row["calls"] == "3"


def test_b1_tests_must_import_the_function(tmp_path: Path, task: Task) -> None:
    no_import = "def test_x() -> None:\n    assert True\n"
    b, _, model = solo(tmp_path, task, [own(1)], art(GOOD, no_import), art(GOOD))
    b.run(reps=1)
    assert "from solution import clamp" in str(model.inputs[1][-1].content)


def test_b1_with_the_real_runner(tmp_path: Path, task: Task) -> None:
    """Lint, mypy and pytest of the subprocess runner accept the placeholder file."""
    tests = (
        "import pytest\n\nfrom solution import clamp\n\n\n"
        "def test_inside() -> None:\n    assert clamp(5, 0, 10) == 5\n\n\n"
        "def test_bounds() -> None:\n    assert clamp(-1, 0, 10) == 0\n"
        "    assert clamp(11, 0, 10) == 10\n\n\n"
        "def test_bad_range() -> None:\n    with pytest.raises(ValueError):\n"
        "        clamp(1, 5, 2)\n"
    )
    code = (
        "def clamp(value: int, low: int, high: int) -> int:\n"
        "    if low > high:\n        raise ValueError(\"low > high\")\n"
        "    return max(low, min(value, high))\n"
    )
    team = Team(developer=[art(code, tests)])
    sandbox = SubprocessSandbox()
    b = Bench({"B1": solo_loop(SoloDeveloper(team.factory, team.runs), sandbox,
                               team.settings)}, [task], sandbox, csv_path=tmp_path / "b.csv")
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["status"], row["own_label"], row["hidden_rate"]) == ("passed",
                                                                     "3/3 tests passed",
                                                                     "1.000")


# --- F-noex: full system without example tests ----------------------------------------


def scripted_deps(settings: Any) -> tuple[Deps, ScriptedSandbox]:
    spec = sample_spec()
    sandbox = ScriptedSandbox([make_report()])
    return Deps(ScriptedAnalyst([spec]), ScriptedDeveloper(CodeArtifact(code=GOOD, notes="")),
                ScriptedQA(sample_test_artifact(spec)), sandbox, settings), sandbox


def test_example_tests_are_on_by_default() -> None:
    assert agent_settings().workflow.example_tests is True
    assert load_settings("config.yaml").workflow.example_tests is True


def test_without_examples_only_turns_off_the_example_tests() -> None:
    settings = agent_settings(max_attempts=2)
    noex = without_examples(settings)
    assert noex.workflow.example_tests is False and noex.workflow.max_attempts == 2
    assert noex.models == settings.models
    assert settings.workflow.example_tests is True  # the original is not changed


def test_f_noex_verifies_with_the_placeholder(tmp_path: Path, task: Task) -> None:
    deps, sandbox = scripted_deps(without_examples(agent_settings()))
    b = bench(tmp_path, task, {"F-noex": full_system(deps)})
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["config"], row["status"], row["hidden_rate"]) == ("F-noex", "passed", "1.000")
    [files] = sandbox.calls
    assert files[EXAMPLES_FILE] == PLACEHOLDER


def test_f_still_runs_the_spec_examples(tmp_path: Path, task: Task) -> None:
    deps, sandbox = scripted_deps(agent_settings())
    bench(tmp_path, task, {"F": full_system(deps)}).run(reps=1)
    [files] = sandbox.calls
    assert files[EXAMPLES_FILE] != PLACEHOLDER and "def test_example_1" in files[EXAMPLES_FILE]


def test_placeholder_passes_the_real_runner() -> None:
    files = {SOLUTION_FILE: GOOD, EXAMPLES_FILE: PLACEHOLDER,
             TESTS_FILE: "from solution import clamp\n\n\n"
                         "def test_x() -> None:\n    assert clamp(1, 0, 2) == 1\n"}
    report = SubprocessSandbox().verify(files, "clamp")
    assert report.stage_failed is None and report.failed == 0
    assert [t.name for t in report.tests if t.file == EXAMPLES_FILE] == ["test_no_example_tests"]


# --- F-see: full system, but QA sees the code -------------------------------------------


def test_qa_sees_code_is_off_by_default() -> None:
    assert agent_settings().workflow.qa_sees_code is False
    assert load_settings("config.yaml").workflow.qa_sees_code is False


def test_qa_sees_code_only_turns_on_that_switch() -> None:
    settings = agent_settings(max_attempts=2)
    see = qa_sees_code(settings)
    assert see.workflow.qa_sees_code is True and see.workflow.max_attempts == 2
    assert see.workflow.example_tests is True and see.models == settings.models
    assert settings.workflow.qa_sees_code is False  # the original is not changed


def test_f_see_shows_the_code_to_qa(tmp_path: Path, task: Task) -> None:
    deps, _ = scripted_deps(qa_sees_code(agent_settings()))
    b = bench(tmp_path, task, {"F-see": full_system(deps)})
    b.run(reps=1)
    [row] = read_rows(b.csv_path)
    assert (row["config"], row["status"], row["hidden_rate"]) == ("F-see", "passed", "1.000")
    assert deps.qa.codes_seen == [GOOD]  # type: ignore[attr-defined]


def test_f_never_shows_the_code_to_qa(tmp_path: Path, task: Task) -> None:
    deps, _ = scripted_deps(agent_settings())
    bench(tmp_path, task, {"F": full_system(deps)}).run(reps=1)
    assert deps.qa.codes_seen == [None]  # type: ignore[attr-defined]
