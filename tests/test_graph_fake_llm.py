"""End-to-end graph scenarios with a fake LLM and a fake sandbox (Phase 2 exit criterion, §16).

Each scenario fixes in advance the reports the sandbox will return and the
answers the agents will give, in order; it then checks that the graph took the
right path, used the right number of attempts and produced the right result.
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

from langgraph.types import Command

from devteam.graph import build_graph, initial_state, run_config, sqlite_checkpointer
from devteam.ports import Deps, QAFixContext
from devteam.schemas import (
    EXAMPLES_FILE,
    SOLUTION_FILE,
    TESTS_FILE,
    CodeArtifact,
    Dispute,
    DisputeResolution,
    TestArtifact,
)
from devteam.settings import Settings, WorkflowSettings
from devteam.testing.fakes import (
    SOLUTION_V1,
    SOLUTION_V2,
    make_report,
    sample_spec,
    sample_test_artifact,
    sample_tests,
)
from tests.conftest import make_harness

QUOTE = "ties broken alphabetically"


def _fix(code: str, *disputes: Dispute) -> CodeArtifact:
    return CodeArtifact(code=code, notes="fix", disputes=list(disputes))


def _dispute(name: str, file: str = TESTS_FILE) -> Dispute:
    return Dispute(test_file=file, test_name=name,  # type: ignore[arg-type]
                   reason="contradicts the spec", spec_quote=QUOTE)


def _nodes(state: dict[str, object]) -> list[str]:
    return [e["node"] for e in state["events"]]  # type: ignore[attr-defined, index]


def _assert_qa_never_saw_code(ctxs: list[QAFixContext]) -> None:
    assert "code" not in {f.name for f in fields(QAFixContext)}
    for ctx in ctxs:
        assert SOLUTION_V1 not in repr(ctx) and SOLUTION_V2 not in repr(ctx)
        assert all(t.file == TESTS_FILE for t in ctx.report.tests)


# ------------------------------------------------------------------ scenarios


def test_passes_on_first_try() -> None:
    h = make_harness(reports=[make_report()])
    out = h.run()

    assert (out["status"], out["outcome_reason"], out["attempt"]) == ("passed", "all_passed", 0)
    assert h.developer.fix_calls == [] and h.qa.fix_calls == []
    # join: verify ran ONCE, after all three parallel nodes had finished
    assert len(h.sandbox.calls) == 1
    files = h.sandbox.calls[0]
    assert set(files) == {SOLUTION_FILE, TESTS_FILE, EXAMPLES_FILE}
    assert files[SOLUTION_FILE] == SOLUTION_V1
    assert "def test_example_1" in files[EXAMPLES_FILE]
    assert _nodes(out).index("verify") > max(
        _nodes(out).index(n) for n in ("developer_write", "qa_write", "make_example_tests")
    )
    assert out["final"] is not None and out["final"]["code"] == SOLUTION_V1


def test_passes_on_second_round() -> None:
    h = make_harness(
        reports=[make_report(failing=[(TESTS_FILE, "test_case_2")]), make_report()],
        dev_fixes=[_fix(SOLUTION_V2)],
    )
    out = h.run()

    assert (out["status"], out["attempt"]) == ("passed", 1)
    ctx = h.developer.fix_calls[0]
    assert list(ctx.failing_test_sources) == [f"{TESTS_FILE}::test_case_2"]
    assert "def test_case_2" in ctx.failing_test_sources[f"{TESTS_FILE}::test_case_2"]
    assert ctx.code == SOLUTION_V1 and ctx.hint is None
    assert h.qa.fix_calls == []
    assert out["final"]["code"] == SOLUTION_V2  # type: ignore[index]


def test_fails_after_three_rounds_and_returns_best_attempt() -> None:
    codes = ["# c1\n" + SOLUTION_V1, "# c2\n" + SOLUTION_V1, "# c3\n" + SOLUTION_V1]
    h = make_harness(
        reports=[
            make_report(failing=[(EXAMPLES_FILE, "test_example_1")]),       # V1: example fails
            make_report(failing=[(TESTS_FILE, "test_case_1")]),             # c1: the best one
            make_report(failing=[(TESTS_FILE, f"test_case_{i}") for i in (1, 2)]),
            make_report(failing=[(TESTS_FILE, f"test_case_{i}") for i in (1, 2, 3)]),
        ],
        dev_fixes=[_fix(c) for c in codes],
    )
    out = h.run()

    assert (out["status"], out["outcome_reason"], out["attempt"]) == ("failed", "max_attempts", 3)
    assert out["final"]["code"] == codes[0]  # type: ignore[index]
    assert out["final"]["label"] == "examples ✓, 4/5 tests passed"  # type: ignore[index]
    assert len(h.developer.fix_calls) == 3
    assert [r["attempt"] for r in out["history"]] == [0, 1, 2, 3]


def test_timeout_sends_hint_to_developer() -> None:
    h = make_harness(reports=[make_report(stage="timeout"), make_report()],
                     dev_fixes=[_fix(SOLUTION_V2)])
    out = h.run()
    assert out["status"] == "passed"
    hint = h.developer.fix_calls[0].hint
    assert hint is not None and "infinite loop" in hint


def test_broken_test_file_goes_to_qa_only() -> None:
    fixed_tests = sample_test_artifact(variant="# fixed")
    h = make_harness(
        reports=[make_report(stage="lint", failing_file=TESTS_FILE, diagnostics="F821 helper"),
                 make_report()],
        qa_fixes=[fixed_tests],
    )
    out = h.run()

    assert (out["status"], out["attempt"]) == ("passed", 1)
    assert h.developer.fix_calls == []
    assert h.qa.fix_calls[0].report.diagnostics == "F821 helper"
    assert h.qa.fix_calls[0].disputes == []
    assert h.sandbox.calls[1][TESTS_FILE] == fixed_tests.code
    _assert_qa_never_saw_code(h.qa.fix_calls)


def test_accepted_dispute_counts_as_one_round() -> None:
    corrected = TestArtifact(
        code=sample_tests(variant="# corrected"),
        dispute_resolutions=[DisputeResolution(test_name="test_case_1", accepted=True,
                                               reason="you are right")],
    )
    h = make_harness(
        reports=[make_report(failing=[(TESTS_FILE, "test_case_1")]), make_report()],
        dev_fixes=[_fix(SOLUTION_V1, _dispute("test_case_1"))],
        qa_fixes=[corrected],
    )
    out = h.run()

    assert (out["status"], out["attempt"]) == ("passed", 1)  # dev_fix + qa_fix = one round
    assert [d.test_name for d in h.qa.fix_calls[0].disputes] == ["test_case_1"]
    assert out["contested_tests"] == []
    assert out["disputes"] == []
    _assert_qa_never_saw_code(h.qa.fix_calls)


def test_repeated_rejected_dispute_becomes_contested() -> None:
    reject = TestArtifact(
        code=sample_tests(),  # tests do not change
        dispute_resolutions=[DisputeResolution(test_name="test_case_1", accepted=False,
                                               reason="the test is right")],
    )
    failing = [(TESTS_FILE, "test_case_1")]
    h = make_harness(
        reports=[make_report(failing=failing)] * 3,
        dev_fixes=[_fix(SOLUTION_V1, _dispute("test_case_1"))] * 2,
        qa_fixes=[reject, reject],
    )
    out = h.run()

    # Code and tests never changed, but dispute rounds are not stagnation; after the
    # second rejection the test became contested, everything else passed, so we stop.
    assert (out["status"], out["outcome_reason"], out["attempt"]) == (
        "passed", "passed_with_contested", 2)
    assert out["contested_tests"] == [f"{TESTS_FILE}::test_case_1"]
    assert out["dispute_counts"] == {f"{TESTS_FILE}::test_case_1": 2}
    assert "1 contested" in out["final"]["label"]  # type: ignore[index]


def test_stagnation_stops_early() -> None:
    failing = [(TESTS_FILE, "test_case_1")]
    h = make_harness(
        reports=[make_report(failing=failing), make_report(failing=failing)],
        dev_fixes=[_fix(SOLUTION_V1)],  # returned the same code, no dispute
    )
    out = h.run()
    assert (out["status"], out["outcome_reason"], out["attempt"]) == ("failed", "stagnation", 1)
    assert len(h.sandbox.calls) == 2


def test_dispute_on_unapproved_example_becomes_contested() -> None:
    # no spec approval in auto mode -> examples_trusted = False
    failing = [(EXAMPLES_FILE, "test_example_1")]
    h = make_harness(
        reports=[make_report(failing=failing), make_report(failing=failing)],
        dev_fixes=[_fix(SOLUTION_V1, _dispute("test_example_1", EXAMPLES_FILE))],
    )
    out = h.run(mode="auto")

    assert out["examples_trusted"] is False
    assert out["contested_tests"] == [f"{EXAMPLES_FILE}::test_example_1"]
    assert h.qa.fix_calls == []  # QA did not write the example tests, so it is not asked
    assert (out["status"], out["outcome_reason"]) == ("passed", "passed_with_contested")


def test_dispute_on_approved_example_is_rejected() -> None:
    h = make_harness(
        reports=[make_report(failing=[(EXAMPLES_FILE, "test_example_1")]), make_report()],
        dev_fixes=[_fix(SOLUTION_V2, _dispute("test_example_1", EXAMPLES_FILE))],
    )
    out, cfg = h.start(mode="interactive")
    assert "__interrupt__" in out
    out = h.graph.invoke(Command(resume={"approved": True}), cfg)  # type: ignore[arg-type]

    assert out["examples_trusted"] is True
    assert out["contested_tests"] == []
    assert any("Dispute rejected" in e["message"] for e in out["events"])
    assert out["status"] == "passed"


# ---------------------------------------------------------------- spec approval


def test_spec_revision_then_approval() -> None:
    first = sample_spec()
    revised = sample_spec(assumptions=["Punctuation is ignored."])
    h = make_harness(reports=[make_report()], specs=[first, revised])

    out, cfg = h.start(mode="interactive")
    payload = out["__interrupt__"][0].value
    assert payload["revision"] == 0 and payload["spec"]["function_name"] == "top_words"
    assert h.developer.write_calls == []  # no code is written before approval

    out = h.graph.invoke(Command(resume={"approved": False, "feedback": "drop punctuation"}),
                         cfg)  # type: ignore[arg-type]
    assert out["__interrupt__"][0].value["revision"] == 1
    assert h.analyst.calls[1].feedback == "drop punctuation"
    assert h.analyst.calls[1].previous == first

    out = h.graph.invoke(Command(resume={"approved": True}), cfg)  # type: ignore[arg-type]
    assert out["status"] == "passed"
    assert out["examples_trusted"] is True
    assert out["spec_revisions"] == 1
    assert h.developer.write_calls == [revised]


def test_spec_revisions_exhausted_continues_with_last_spec() -> None:
    settings = Settings(workflow=WorkflowSettings(max_spec_revisions=0))
    h = make_harness(reports=[make_report()], settings=settings)

    out, cfg = h.start(mode="interactive")
    out = h.graph.invoke(Command(resume={"approved": False, "feedback": "change it"}),
                         cfg)  # type: ignore[arg-type]

    assert len(h.analyst.calls) == 1
    assert out["status"] == "passed"
    assert out["examples_trusted"] is False  # the user did not approve the final version


def test_sqlite_checkpointer_resumes_in_a_new_graph(tmp_path: Path) -> None:
    db = tmp_path / "checkpoints.sqlite"
    settings = Settings()
    h = make_harness(reports=[make_report()])
    deps = Deps(h.analyst, h.developer, h.qa, h.sandbox, settings)

    state = initial_state("request", settings=settings, mode="interactive")
    cfg = run_config(state["run_id"], settings)
    first = build_graph(deps, sqlite_checkpointer(db))
    assert "__interrupt__" in first.invoke(state, cfg)

    # As if the app had restarted: new connection, new graph, same thread_id
    second = build_graph(deps, sqlite_checkpointer(db))
    out = second.invoke(Command(resume={"approved": True}), cfg)
    assert out["status"] == "passed"


# --- F-see (benchmark configuration, §15.2): QA sees the code ---------------------------

SEE = Settings(workflow=WorkflowSettings(qa_sees_code=True))


def test_f_see_qa_writes_after_reading_the_developers_code() -> None:
    h = make_harness(reports=[make_report()], settings=SEE)
    out = h.run()

    assert out["status"] == "passed"
    assert h.qa.codes_seen == [SOLUTION_V1]
    nodes = _nodes(out)
    assert nodes.index("qa_write") > nodes.index("developer_write")
    assert len(h.sandbox.calls) == 1  # the join still waits for QA and the example tests
    assert any("after reading the code" in e["message"] for e in out["events"])


def test_f_see_qa_fix_sees_the_current_code() -> None:
    corrected = TestArtifact(
        code=sample_tests(variant="# corrected"),
        dispute_resolutions=[DisputeResolution(test_name="test_case_1", accepted=True,
                                               reason="you are right")],
    )
    h = make_harness(
        reports=[make_report(failing=[(TESTS_FILE, "test_case_1")]), make_report()],
        dev_fixes=[_fix(SOLUTION_V2, _dispute("test_case_1"))],
        qa_fixes=[corrected],
        settings=SEE,
    )
    out = h.run()
    assert out["status"] == "passed"
    assert h.qa.codes_seen == [SOLUTION_V1, SOLUTION_V2]  # write, then fix after the dispute


def test_f_never_shows_the_code_to_qa() -> None:
    corrected = TestArtifact(
        code=sample_tests(variant="# corrected"),
        dispute_resolutions=[DisputeResolution(test_name="test_case_1", accepted=True,
                                               reason="you are right")],
    )
    h = make_harness(
        reports=[make_report(failing=[(TESTS_FILE, "test_case_1")]), make_report()],
        dev_fixes=[_fix(SOLUTION_V2, _dispute("test_case_1"))],
        qa_fixes=[corrected],
    )
    out = h.run()
    assert h.qa.codes_seen == [None, None]
    assert any("without seeing the code" in e["message"] for e in out["events"])


def test_f_see_developer_abort_skips_qa() -> None:
    from devteam.llm.usage import BudgetExceeded
    from devteam.ports import AgentResult

    class Broke:
        def write(self, spec: object) -> AgentResult[CodeArtifact]:
            raise BudgetExceeded(130_000, 120_000)

    h = make_harness(reports=[], settings=SEE)
    deps = Deps(h.analyst, Broke(), h.qa, h.sandbox, SEE)  # type: ignore[arg-type]
    state = initial_state("x", settings=SEE, mode="auto")
    out = build_graph(deps).invoke(state, run_config(state["run_id"], SEE))
    assert (out["status"], out["outcome_reason"]) == ("aborted", "budget_exceeded")
    assert h.qa.codes_seen == [] and h.sandbox.calls == []
