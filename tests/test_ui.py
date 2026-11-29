"""Streamlit page logic (Phase 5a, design §10.2) with fake agents and sandbox, no Streamlit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from devteam.events import event
from devteam.ports import Deps
from devteam.schemas import EXAMPLES_FILE, TESTS_FILE, CodeArtifact, VerifyReport
from devteam.session import Session
from devteam.settings import Settings
from devteam.state import Event
from devteam.testing.fakes import (
    SOLUTION_V1,
    SOLUTION_V2,
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    make_report,
    sample_spec,
    sample_test_artifact,
)
from devteam.ui import flow, layout, panels


def fake_deps(settings: Settings, *, specs: int = 1, fail_first: bool = False) -> Deps:
    spec = sample_spec()
    reports = [make_report(failing=[(TESTS_FILE, "test_case_1")])] if fail_first else []
    reports.append(make_report())
    return Deps(
        ScriptedAnalyst([spec] * specs),
        ScriptedDeveloper(CodeArtifact(code=SOLUTION_V1 if fail_first else SOLUTION_V2,
                                       notes="v1"),
                          [CodeArtifact(code=SOLUTION_V2, notes="v2")]),
        ScriptedQA(sample_test_artifact(spec)),
        ScriptedSandbox(reports),
        settings,
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})


def controller(settings: Settings, **kwargs: Any) -> flow.RunController:
    return flow.RunController(Session(fake_deps(settings, **kwargs), settings))


# --- flow: pause, approve, revise, reload ---------------------------------------------


def test_start_pauses_at_spec_approval(settings: Settings) -> None:
    ctl = controller(settings)
    live = flow.LiveRun()
    result = ctl.start("abc123", "top words", require_approval=True, live=live)

    assert (result.run_id, result.outcome) == ("abc123", "paused")
    view = ctl.view("abc123")
    assert view.phase == "awaiting_approval"
    assert view.pending is not None and view.pending["revision"] == 0
    assert view.pending["spec"]["function_name"] == "top_words"
    # the live view already saw the Analyst's output
    assert [e["node"] for e in live.events] == ["analyst"]
    assert live.values["spec"]["function_name"] == "top_words"


def test_approve_runs_to_the_end(settings: Settings) -> None:
    ctl = controller(settings, fail_first=True)
    ctl.start("r1", "top words", require_approval=True, live=flow.LiveRun())

    live = flow.LiveRun.from_state(ctl.view("r1").values)
    done = ctl.answer("r1", flow.approve(), live)
    assert (done.outcome, done.status) == ("finished", "passed")
    view = ctl.view("r1")
    assert view.phase == "finished" and view.values["examples_trusted"] is True
    assert live.events[0]["node"] == "analyst"  # the earlier events are kept
    assert live.events[-1]["node"] == "finalize"
    assert live.values["attempt"] == 1 and len(live.values["usage"]) == len(
        view.values["usage"])


def test_revise_pauses_again_with_the_new_spec(settings: Settings) -> None:
    ctl = controller(settings, specs=2)
    ctl.start("r2", "top words", require_approval=True, live=flow.LiveRun())

    again = ctl.answer("r2", flow.revise("  use k=10 by default "),
                       flow.LiveRun.from_state(ctl.view("r2").values))
    assert again.outcome == "paused"  # the second question waits for the next click
    view = ctl.view("r2")
    assert view.pending is not None and view.pending["revision"] == 1

    done = ctl.answer("r2", flow.approve(), flow.LiveRun.from_state(view.values))
    assert done.status == "passed"


def test_revise_feedback_reaches_the_analyst(settings: Settings) -> None:
    deps = fake_deps(settings, specs=2)
    ctl = flow.RunController(Session(deps, settings))
    ctl.start("r3", "top words", require_approval=True, live=flow.LiveRun())
    ctl.answer("r3", flow.revise("use k=10 by default"), flow.LiveRun())
    assert isinstance(deps.analyst, ScriptedAnalyst)
    assert deps.analyst.calls[1].feedback == "use k=10 by default"


def test_without_approval_the_run_finishes_untrusted(settings: Settings) -> None:
    ctl = controller(settings)
    result = ctl.start("r4", "top words", require_approval=False, live=flow.LiveRun())
    assert (result.outcome, result.status) == ("finished", "passed")
    view = ctl.view("r4")
    assert view.values["mode"] == "auto" and view.values["examples_trusted"] is False


def test_reload_draws_from_the_checkpoint(settings: Settings) -> None:
    controller(settings).start("r5", "top words", require_approval=True, live=flow.LiveRun())
    # a reloaded page builds everything again; only the run id survives (in the URL)
    view = controller(settings).view("r5")
    assert view.phase == "awaiting_approval"
    assert [s.agent for s in layout.steps(view.values["events"], view.values)] == ["Analyst"]


def test_interrupted_run_continues(settings: Settings) -> None:
    deps = fake_deps(settings)
    session = Session(deps, settings)
    seen: list[str] = []

    def stop_at_verify(e: Event) -> None:
        seen.append(e["node"])
        if e["node"] == "make_example_tests":
            raise KeyboardInterrupt  # what a page rerun does mid-stream

    with pytest.raises(KeyboardInterrupt):
        session.start("x", mode="auto", run_id="r6", on_event=stop_at_verify,
                      ask_spec=flow.pause)
    ctl = flow.RunController(session)
    assert ctl.view("r6").phase == "interrupted"
    # every writer had finished, so `next` is empty, but the step was not committed yet
    live = flow.LiveRun.from_state(ctl.view("r6").values)
    done = ctl.resume("r6", live)
    assert done.status == "passed" and ctl.view("r6").phase == "finished"
    assert "cached" not in live.values  # replayed steps' metadata is not state


def test_unknown_run_is_idle(settings: Settings) -> None:
    assert controller(settings).view("nope").phase == "idle"


def test_answer_once_and_inputs() -> None:
    ask = flow.answer_once({"approved": True})
    assert ask({}) == {"approved": True}
    assert ask({}) is None
    assert flow.pause({}) is None
    assert flow.clean_request("  a   function \n that adds ") == "a function that adds"
    with pytest.raises(ValueError):
        flow.clean_request("   ")
    with pytest.raises(ValueError):
        flow.revise(" ")
    assert flow.revise(" more ") == {"approved": False, "feedback": "more"}
    assert len(flow.new_run_id()) == 12


def test_live_run_merges_updates() -> None:
    redraws: list[int] = []
    live = flow.LiveRun({"usage": [{"node": "analyst"}]},
                        redraw=lambda run: redraws.append(len(run.events)))
    live.on_update("developer_write", {"code": "x", "usage": [{"node": "developer"}],
                                       "events": [{"ignored": True}]})
    live.on_update("developer_fix", {"code": "y"})
    live.on_event(event("developer_write", "end", "done"))
    assert live.values["code"] == "y"
    assert [u["node"] for u in live.values["usage"]] == ["analyst", "developer"]
    assert "events" not in live.values and len(live.events) == 1 and redraws == [1]


# --- panels ---------------------------------------------------------------------------


def test_agent_details() -> None:
    spec = sample_spec()
    values = {"request": "top words", "spec": spec.model_dump(), "examples_trusted": True,
              "code": "a\nb\n", "tests": "def test_a():\n    pass\ndef test_b():\n    pass\n",
              "coverage_map": {"empty text": ["test_a"]}, "history": [{}]}
    assert panels.agent_inputs("analyst", values) == ["Request: top words"]
    assert "Examples approved by the user: yes" in panels.agent_inputs("developer", values)
    assert "QA never sees the code" in panels.agent_inputs("qa", values)[0]
    assert "solution.py: 2 lines" in panels.agent_summary("developer", values)
    assert panels.agent_summary("qa", values) == ["test_solution.py: 2 test functions",
                                                  "Edge cases with a mapped test: 1/3"]
    assert panels.agent_summary("sandbox", values) == ["Verification rounds: 1"]


def test_stage_rows() -> None:
    marks = [r.mark for r in panels.stage_rows(make_report(stage="types"))]
    assert marks == ["passed", "passed", "passed", "failed", "not_run"]
    assert all(r.mark == "passed" for r in panels.stage_rows(make_report()))
    assert panels.failed_stage(make_report(stage="collection")) == "tests"
    assert panels.failed_stage(VerifyReport(stage_failed="timeout",
                                            diagnostics="mypy timed out")) == "types"
    assert panels.failed_stage(VerifyReport(stage_failed="timeout")) == "tests"


def test_verification_view_marks_contested_and_truncates() -> None:
    report = make_report(failing=[(TESTS_FILE, "test_case_1"), (EXAMPLES_FILE, "test_example_2")])
    data = report.model_dump()
    data["diagnostics"] = "x" * (panels.DIAGNOSTICS_LIMIT + 50)
    view = panels.verification_view(data, [f"{EXAMPLES_FILE}::test_example_2"])
    outcomes = {t.name: t.outcome for t in view.tests}
    assert outcomes["test_case_1"] == "failed" and outcomes["test_example_2"] == "contested"
    assert (view.passed, view.failed, view.contested) == (6, 1, 1)
    assert view.diagnostics.endswith("(50 more characters)")
    assert view.stages[-1].mark == "failed"


def test_run_verification_prefers_the_final_report() -> None:
    latest, best = make_report(failing=[(TESTS_FILE, "test_case_1")]), make_report()
    values: dict[str, Any] = {"report": latest.model_dump(), "contested_tests": []}
    view = panels.run_verification(values)
    assert view is not None and view.failed == 1
    values["final"] = {"report": best.model_dump(), "label": "best"}
    view = panels.run_verification(values)
    assert view is not None and (view.failed, view.label) == (0, "best")
    values["final"] = {"report": {}, "label": "not verified"}
    assert panels.run_verification(values) is None
    assert panels.run_verification({}) is None


def test_result_view(settings: Settings) -> None:
    ctl = controller(settings)
    ctl.start("r7", "top words", require_approval=False, live=flow.LiveRun())
    values = ctl.view("r7").values
    result = panels.result_view(values)
    assert result is not None and result.passed
    assert result.attempts == 0 and result.aborts == []
    assert panels.result_view({"status": "running"}) is None
