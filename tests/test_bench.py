"""Benchmark task loader, hidden-test and mutant scoring, tournament loop and summary.

The tournament tests run the real graph with the scripted Phase 2 agents and a scripted
scoring sandbox. The scoring tests at the bottom use the real runner: through the
subprocess backend (no Docker) and once through Docker (marked).
"""

from __future__ import annotations

import csv
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from devteam.bench.scoring import (
    check_task,
    failure,
    reference_total,
    run_hidden,
    run_mutants,
)
from devteam.bench.tasks import Task, TaskError, load_task, load_tasks
from devteam.bench.tournament import (
    Tournament,
    done_rows,
    family_conflict,
    fixed_models,
    format_summary,
    parse_fixed,
    read_rows,
    summarize,
)
from devteam.execution.sandbox import SubprocessSandbox
from devteam.llm.factory import AllModelsFailed, Attempt, ModelFactory
from devteam.ports import AgentResult, Deps
from devteam.schemas import (
    EXAMPLES_FILE,
    SOLUTION_FILE,
    TESTS_FILE,
    CodeArtifact,
    Spec,
    TestResult,
    VerifyReport,
)
from devteam.settings import Settings
from devteam.testing.fakes import (
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    make_report,
    sample_spec,
    sample_test_artifact,
)
from tests.agent_fakes import MODELS, agent_settings, api_keys

FIXTURES = Path(__file__).parent / "fixtures" / "bench_tasks"
CLAMP = FIXTURES / "001_clamp"


@pytest.fixture
def task() -> Task:
    return load_task(CLAMP)


# --- loader ---------------------------------------------------------------------------


def test_fixture_task_loads(task: Task) -> None:
    assert task.id == "001_clamp"
    assert task.meta.difficulty == "easy"
    assert task.function_name == "clamp"
    assert list(task.mutants) == ["m1_upper_bound.py", "m2_no_error.py"]
    assert load_tasks(FIXTURES, ["001"])[0].id == "001_clamp"
    assert [t.id for t in load_tasks(FIXTURES)] == ["001_clamp"]


def test_unknown_task_and_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(TaskError, match="unknown task"):
        load_tasks(FIXTURES, ["999"])
    with pytest.raises(TaskError, match="Phase 6a"):
        load_tasks(tmp_path / "benchmark" / "tasks")


def _broken(tmp_path: Path) -> Path:
    folder = tmp_path / "7_Bad"
    shutil.copytree(CLAMP, folder)
    (folder / "task.yaml").write_text(
        (CLAMP / "task.yaml").read_text(encoding="utf-8").replace(
            "def clamp(", "def clip("), encoding="utf-8")
    (folder / "hidden_test.py").write_text("import solution\n", encoding="utf-8")
    (folder / "reference.py").write_text("def other() -> None: ...\n", encoding="utf-8")
    (folder / "mutants" / "m3_same.py").write_text("def other() -> None: ...\n",
                                                 encoding="utf-8")
    return folder


def test_broken_task_lists_every_problem(tmp_path: Path) -> None:
    with pytest.raises(TaskError) as info:
        load_task(_broken(tmp_path))
    text = str(info.value)
    for problem in ("001_short_name", "`signature` must be `function_name`",
                    "from solution import clamp", "reference.py must define",
                    "m3_same.py is identical"):
        assert problem in text


def test_task_yaml_schema_is_strict(tmp_path: Path) -> None:
    folder = tmp_path / "002_x"
    shutil.copytree(CLAMP, folder)
    (folder / "task.yaml").write_text(
        "request: r\ndifficulty: trivial\ncategory: c\nfunction_name: clamp\n"
        "signature: 'def clamp(value, low: int, high: int) -> int'\nextra: 1\n",
        encoding="utf-8")
    with pytest.raises(TaskError) as info:
        load_task(folder)
    text = str(info.value)
    assert "difficulty" in text and "without type annotations" in text and "extra" in text


# --- scoring with a scripted sandbox --------------------------------------------------


def _report(passed: int, failed: int = 0, stage: str | None = None) -> VerifyReport:
    tests = [TestResult(file=TESTS_FILE, name=f"t{i}", outcome="passed")
             for i in range(passed)]
    tests += [TestResult(file=TESTS_FILE, name=f"f{i}", outcome="failed")
              for i in range(failed)]
    if failed and stage is None:
        stage = "tests"
    return VerifyReport(stage_failed=stage, tests=tests, passed=passed,  # type: ignore[arg-type]
                        failed=failed)


class BenchFake:
    """Scoring sandbox: the report depends on which solution and tests it gets."""

    def __init__(self, answer: Callable[[str, str], VerifyReport]) -> None:
        self.answer = answer
        self.calls: list[tuple[dict[str, str], bool]] = []

    def verify(self, files: Mapping[str, str], function_name: str, *,
               tests_only: bool = False) -> VerifyReport:
        self.calls.append((dict(files), tests_only))
        return self.answer(files[SOLUTION_FILE], files[TESTS_FILE])


def test_hidden_total_comes_from_the_reference(task: Task) -> None:
    def answer(solution: str, tests: str) -> VerifyReport:
        if solution == task.reference:
            return _report(7)
        return _report(0, stage="collection")  # e.g. the code does not import

    sandbox = BenchFake(answer)
    total = reference_total(sandbox, task)
    result = run_hidden(sandbox, task, "def clamp(): ...", total)
    assert (result.passed, result.total, result.rate) == (0, 7, 0.0)
    assert result.detail.startswith("stage collection")
    files, tests_only = sandbox.calls[-1]
    assert tests_only and files[EXAMPLES_FILE] == "" and files[TESTS_FILE] == task.hidden_test
    assert run_hidden(sandbox, task, "  ", total).detail == "the run produced no code"


def test_reference_that_fails_is_an_error(task: Task) -> None:
    with pytest.raises(ValueError, match=r"reference.py fails"):
        reference_total(BenchFake(lambda s, t: _report(6, 1)), task)


def test_mutants_are_scored_only_if_the_tests_pass_on_the_reference(task: Task) -> None:
    m1, m2 = task.mutants.values()

    def answer(solution: str, tests: str) -> VerifyReport:
        return {task.reference: _report(4), m1: _report(3, 1), m2: _report(4)}[solution]

    result = run_mutants(BenchFake(answer), task, "QA TESTS")
    assert result.reference_ok
    assert (result.caught, result.missed, result.rate) == (["m1_upper_bound.py"],
                                                          ["m2_no_error.py"], 0.5)

    wrong = run_mutants(BenchFake(lambda s, t: _report(3, 1)), task, "QA TESTS")
    assert not wrong.reference_ok and wrong.rate is None
    assert wrong.detail.startswith("1 failing")
    assert run_mutants(BenchFake(answer), task, "").detail == "the run produced no tests"


def test_mutant_that_never_reaches_the_tests_is_not_scored(task: Task) -> None:
    m1, m2 = task.mutants.values()

    def answer(solution: str, tests: str) -> VerifyReport:
        # m2 stands for a mutant that is rejected before any test runs (e.g. a banned import)
        return {task.reference: _report(4), m1: _report(3, 1),
                m2: _report(0, stage="imports")}[solution]

    result = run_mutants(BenchFake(answer), task, "QA TESTS")
    assert (result.caught, result.missed, result.invalid) == (["m1_upper_bound.py"], [],
                                                             ["m2_no_error.py"])
    assert result.rate == 1.0  # 1 of the 1 scorable mutants
    assert "m2_no_error.py" in result.detail

    def hidden(solution: str, tests: str) -> VerifyReport:
        return {task.reference: _report(7), m1: _report(6, 1),
                m2: _report(0, stage="syntax")}[solution]

    problems = check_task(BenchFake(hidden), task)
    assert problems == ["mutants/m2_no_error.py never reaches the tests (stage syntax: )"]


def test_failure_text() -> None:
    assert failure(_report(3)) == ""
    assert failure(_report(0)) == "no tests ran"
    assert failure(_report(1, 2)) == "2 failing: f0, f1"


# --- tournament -----------------------------------------------------------------------

DEV, QA_MODEL, ANALYST = MODELS["developer"], MODELS["qa"], MODELS["analyst"]
DEV_CODE = "def clamp(value: int, low: int, high: int) -> int:\n    return value\n"


class Runs:
    """Builds the scripted agents for every run and records the factory pins."""

    def __init__(self, settings: Settings, *, developer_fails: bool = False,
                 failure: list[Attempt] | None = None) -> None:
        self.settings = settings
        self.developer_fails = developer_fails
        self.failure = failure or []
        self.pins: list[dict[str, str]] = []
        self.analysts: list[ScriptedAnalyst] = []

    def __call__(self, factory: ModelFactory) -> Deps:
        self.pins.append({role: spec.key for role, spec in factory.pins.items()})
        spec = sample_spec()
        analyst = ScriptedAnalyst([spec])
        self.analysts.append(analyst)
        developer: Any = ScriptedDeveloper(CodeArtifact(code=DEV_CODE, notes=""))
        if self.developer_fails:
            developer = FailingDeveloper(self.failure)
        return Deps(analyst, developer, ScriptedQA(sample_test_artifact(spec)),
                    ScriptedSandbox([make_report()]), self.settings)


class FailingDeveloper:
    def __init__(self, attempts: list[Attempt]) -> None:
        self.attempts = attempts

    def write(self, spec: Spec) -> AgentResult[CodeArtifact]:
        raise AllModelsFailed("developer", self.attempts)

    def fix(self, ctx: Any) -> AgentResult[CodeArtifact]:
        raise AssertionError("not reached")


def scoring(task: Task) -> BenchFake:
    m1, m2 = task.mutants.values()

    def answer(solution: str, tests: str) -> VerifyReport:
        if tests == task.hidden_test:
            return _report(7) if solution == task.reference else _report(5, 2)
        return {task.reference: _report(5), m1: _report(4, 1), m2: _report(5)}[solution]

    return BenchFake(answer)


def tournament(tmp_path: Path, task: Task, role: Any = "developer",
               settings: Settings | None = None, **runs: Any) -> tuple[Tournament, Runs]:
    settings = settings or agent_settings()
    factory = ModelFactory(settings, api_keys(), sleep=lambda _: None)
    make = Runs(settings, **runs)
    fixed = fixed_models(factory, role, {})
    t = Tournament(role, factory, settings, [task], scoring(task), make, fixed,
                   csv_path=tmp_path / "results" / "tournament.csv")
    return t, make


def test_developer_tournament_writes_one_row_per_run(tmp_path: Path, task: Task) -> None:
    t, runs = tournament(tmp_path, task)
    report = t.run([DEV], reps=2)
    assert (report.written, report.already_done, report.stopped) == (2, 0, None)
    rows = read_rows(t.csv_path)
    assert [(r["model"], r["task"], r["rep"]) for r in rows] == [
        (DEV, "001_clamp", "1"), (DEV, "001_clamp", "2")]
    row = rows[0]
    assert (row["status"], row["hidden_passed"], row["hidden_total"]) == ("passed", "5", "7")
    assert row["hidden_rate"] == "0.714" and row["mutant_rate"] == ""
    assert row["fix_rounds"] == "0" and row["difficulty"] == "easy"
    # every role is pinned: the candidate plus the first model of the other chains
    assert runs.pins[0] == {"developer": DEV, "analyst": ANALYST, "qa": QA_MODEL}
    # benchmark mode: the task's signature is forced on the Analyst
    assert runs.analysts[0].calls[0].forced_signature == task.meta.signature


def test_a_second_call_skips_the_rows_already_written(tmp_path: Path, task: Task) -> None:
    t, _ = tournament(tmp_path, task)
    t.run([DEV], reps=1)
    report = t.run([DEV], reps=2)
    assert (report.written, report.already_done) == (1, 1)
    assert done_rows(t.csv_path) == {("developer", DEV, "001_clamp", 1),
                                     ("developer", DEV, "001_clamp", 2)}


def test_qa_tournament_scores_mutants(tmp_path: Path, task: Task) -> None:
    t, runs = tournament(tmp_path, task, role="qa")
    t.run([QA_MODEL], reps=1)
    row = read_rows(t.csv_path)[0]
    assert (row["qa_reference_ok"], row["mutants_caught"], row["mutants_total"]) == (
        "1", "1", "2")
    assert row["mutant_rate"] == "0.500"
    assert runs.pins[0]["qa"] == QA_MODEL and runs.pins[0]["developer"] == DEV


def test_a_candidate_of_the_partners_family_is_skipped(tmp_path: Path, task: Task) -> None:
    t, runs = tournament(tmp_path, task)
    # QA's model as a Developer candidate: same family as the fixed QA model
    assert family_conflict(t.factory, "developer", QA_MODEL, t.fixed) is not None
    report = t.run([QA_MODEL], reps=1)
    assert report.written == 0 and len(report.skipped) == 1
    assert "must not share a family" in report.skipped[0]
    assert runs.pins == [] and not t.csv_path.exists()


def test_all_models_failed_stops_without_a_row(tmp_path: Path, task: Task) -> None:
    t, _ = tournament(tmp_path, task, developer_fails=True)
    report = t.run([DEV], reps=3)
    assert report.written == 0
    assert report.stopped is not None and DEV in report.stopped
    assert not t.csv_path.exists()


def test_a_transient_failure_stops_without_a_row(tmp_path: Path, task: Task) -> None:
    t, _ = tournament(tmp_path, task, developer_fails=True,
                      failure=[Attempt(DEV, "failed", "429 Too Many Requests", transient=True)])
    report = t.run([DEV], reps=3)
    assert report.written == 0 and report.stopped is not None
    assert not t.csv_path.exists()


def test_a_lasting_failure_of_the_candidate_is_a_scored_row(tmp_path: Path,
                                                            task: Task) -> None:
    # e.g. 400 "Failed to generate JSON": retrying until it works would hide the failure
    t, _ = tournament(tmp_path, task, developer_fails=True,
                      failure=[Attempt(DEV, "failed", "BadRequestError: 400")])
    report = t.run([DEV], reps=2)
    assert (report.written, report.stopped) == (2, None)
    row = read_rows(t.csv_path)[0]
    assert (row["status"], row["outcome_reason"]) == ("aborted", "all_models_failed")
    assert (row["hidden_passed"], row["hidden_total"]) == ("0", "7")
    [s] = summarize(read_rows(t.csv_path), "developer")
    assert s.aborted == 2 and s.hidden_pass == (0.0, 0.0)


def test_a_failing_fixed_role_is_retried_then_stops(tmp_path: Path, task: Task) -> None:
    # QA tournament: the pinned Developer fails, which says nothing about the QA candidate
    t, runs = tournament(tmp_path, task, role="qa", developer_fails=True,
                         failure=[Attempt(DEV, "failed", "BadRequestError: 400")])
    report = t.run([QA_MODEL], reps=2)
    assert report.written == 0 and report.stopped is not None
    assert "fixed developer_write failed" in report.stopped
    assert len(runs.pins) == 3  # the same run three times, then the tournament stops
    assert not t.csv_path.exists()


def test_only_the_candidates_own_node_counts_as_its_failure(tmp_path: Path,
                                                            task: Task) -> None:
    t, _ = tournament(tmp_path, task, role="qa")
    assert t.own_node({"node": "qa_fix"}) and t.own_node({"node": "qa_write"})
    assert not t.own_node({"node": "developer_write"})
    assert not t.own_node({"node": "analyst"})


def test_all_models_failed_knows_if_waiting_can_help() -> None:
    lasting = Attempt("a", "failed", "400")
    assert not AllModelsFailed("qa", [lasting]).transient
    assert AllModelsFailed("qa", [lasting, Attempt("b", "failed", "503", True)]).transient
    assert AllModelsFailed("qa", [Attempt("a", "skipped", "no key")]).transient
    assert AllModelsFailed("qa", []).transient


def test_fixed_models_can_be_given(task: Task) -> None:
    factory = ModelFactory(agent_settings(), api_keys())
    assert fixed_models(factory, "qa", {"developer": DEV}) == {
        "analyst": ANALYST, "developer": DEV}
    assert parse_fixed(["qa=nvidia:x", "analyst=groq:y"]) == {"qa": "nvidia:x",
                                                              "analyst": "groq:y"}
    with pytest.raises(ValueError):
        parse_fixed(["tester=groq:y"])


def _row(model: str, task: str, rep: int, rate: float, **extra: Any) -> dict[str, str]:
    row = {"role": "qa", "model": model, "task": task, "rep": str(rep),
           "hidden_rate": f"{rate:.3f}", "fix_rounds": "1", "duration_s": "10",
           "tokens": "1000", "mutant_rate": "", "qa_reference_ok": "1"}
    row.update({k: str(v) for k, v in extra.items()})
    return row


def test_summary_is_mean_and_std_over_repetitions() -> None:
    rows = [
        _row("m", "001", 1, 1.0, mutant_rate="1.0"), _row("m", "002", 1, 0.5, mutant_rate="0.5"),
        _row("m", "001", 2, 1.0, mutant_rate="", qa_reference_ok="0"),
        _row("m", "002", 2, 1.0, mutant_rate="0.5"),
        _row("other", "001", 1, 0.0), {**_row("m", "001", 3, 1.0), "role": "developer"},
    ]
    [s] = summarize(rows, "qa", ["m"])
    assert s.runs == 4
    assert s.hidden_pass[0] == pytest.approx(0.75)  # rep 1: 1 of 2 tasks, rep 2: 2 of 2
    assert s.hidden_pass[1] == pytest.approx(0.3536, abs=1e-3)
    assert s.hidden_tests == pytest.approx(0.875)
    assert s.mutants is not None and s.mutants[0] == pytest.approx(0.5)  # 0.75 and 0.25
    assert s.reference_fails == 1
    text = format_summary([s])
    assert "75% ± 35" in text and "mutants caught" in text


# --- scoring with the real runner -----------------------------------------------------

GOOD_QA_TESTS = '''import pytest

from solution import clamp


def test_inside() -> None:
    assert clamp(5, 0, 10) == 5


def test_upper_bound_is_inclusive() -> None:
    assert clamp(10, 0, 10) == 10


def test_low_greater_than_high() -> None:
    with pytest.raises(ValueError):
        clamp(1, 5, 2)
'''


@pytest.fixture(scope="module")
def subprocess_sandbox() -> SubprocessSandbox:
    return SubprocessSandbox()


def test_real_runner_scores_hidden_tests_and_mutants(
    subprocess_sandbox: SubprocessSandbox, task: Task
) -> None:
    assert check_task(subprocess_sandbox, task) == []
    total = reference_total(subprocess_sandbox, task)
    assert total == 7
    buggy = run_hidden(subprocess_sandbox, task, task.mutants["m1_upper_bound.py"], total)
    assert (buggy.passed, buggy.total) == (5, 7)
    mutants = run_mutants(subprocess_sandbox, task, GOOD_QA_TESTS)
    assert mutants.reference_ok and mutants.rate == 1.0


@pytest.mark.docker
def test_docker_sandbox_scores_the_fixture_task(task: Task) -> None:
    from devteam.execution.sandbox import DockerSandbox, SandboxUnavailable

    try:
        sandbox = DockerSandbox()
    except SandboxUnavailable as exc:
        pytest.skip(str(exc))
    assert check_task(sandbox, task) == []
    mutants = run_mutants(sandbox, task, GOOD_QA_TESTS.replace("== 10\n", "== 9\n"))
    assert not mutants.reference_ok  # a wrong test fails on the reference


def test_rows_round_trip_through_csv(tmp_path: Path, task: Task) -> None:
    t, _ = tournament(tmp_path, task)
    t.run([DEV], reps=1)
    with t.csv_path.open(encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    assert header[:4] == ["time", "role", "model", "task"]
