"""Page layout logic (Phase 5a): live graph states, fix counters, DOT, strip, feed, tabs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from devteam.events import event
from devteam.graph import FAN_OUT, build_graph
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.settings import Settings
from devteam.state import Event
from devteam.testing.fakes import make_report, sample_spec
from devteam.ui import graph_view, layout
from devteam.ui.graph_view import END, START
from tests.test_ui import fake_deps


@pytest.fixture
def topo(tmp_path: Path) -> graph_view.Topology:
    settings = Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})
    return graph_view.topology(build_graph(fake_deps(settings)).get_graph())


def evs(*nodes: str) -> list[Event]:
    return [event(n, "end", f"{n} done") for n in nodes]


def failing_state(**extra: Any) -> dict[str, Any]:
    report = make_report(failing=[(TESTS_FILE, "test_case_1")])
    return {"spec": sample_spec().model_dump(), "report": report.model_dump(), "attempt": 0,
            "max_attempts": 3, "history": [], "contested_tests": [], **extra}


# --- topology ------------------------------------------------------------------------


def test_topology_follows_the_compiled_graph(topo: graph_view.Topology) -> None:
    inner = set(topo.nodes) - {START, END}
    assert inner == set(graph_view.NODE_LABELS)  # a new node needs a label
    for source, target in graph_view.LOOP_LABELS:
        assert topo.has_edge(source, target)
    assert all(topo.has_edge(n, "verify") for n in FAN_OUT)
    conditional = {(e.source, e.target): e.conditional for e in topo.edges}
    assert conditional[("verify", "developer_fix")] is True
    assert conditional[("developer_write", "verify")] is False


# --- running node --------------------------------------------------------------------


def test_running_nodes_before_and_after_the_spec() -> None:
    assert graph_view.running_nodes([], {}) == ["analyst"]
    assert graph_view.running_nodes(evs("analyst"), {}) == ["spec_review"]
    aborted = {"aborts": [{"node": "analyst"}]}
    assert graph_view.running_nodes(evs("analyst"), aborted) == ["finalize"]
    assert graph_view.running_nodes(evs("analyst", "spec_review"), {}) == FAN_OUT
    revise = {"spec_feedback": "shorter"}
    assert graph_view.running_nodes(evs("analyst", "spec_review"), revise) == ["analyst"]


def test_running_nodes_wait_for_the_join() -> None:
    first = evs("analyst", "spec_review", "qa_write")
    assert graph_view.running_nodes(first, {}) == ["developer_write", "make_example_tests"]
    assert graph_view.running_nodes(evs("analyst", "spec_review", *FAN_OUT), {}) == ["verify"]
    # after a revision only the branches of the latest approval count
    again = evs("analyst", "spec_review", "analyst", "spec_review", "developer_write")
    assert graph_view.running_nodes(again, {}) == ["qa_write", "make_example_tests"]


def test_running_nodes_follow_the_router() -> None:
    after_verify = evs("analyst", "spec_review", *FAN_OUT, "verify")
    assert graph_view.running_nodes(after_verify, failing_state()) == ["developer_fix"]
    assert graph_view.running_nodes(after_verify, failing_state(attempt=3)) == ["finalize"]
    passing = {**failing_state(), "report": make_report().model_dump()}
    assert graph_view.running_nodes(after_verify, passing) == ["finalize"]
    assert graph_view.running_nodes(evs("verify", "developer_fix"), {"disputes": [{}]}) \
        == ["qa_fix"]
    assert graph_view.running_nodes(evs("verify", "developer_fix"), {}) == ["verify"]
    assert graph_view.running_nodes(evs("verify", "qa_fix"), {}) == ["verify"]
    assert graph_view.running_nodes(evs("verify", "finalize"), {}) == []


# --- node states and counters --------------------------------------------------------


def test_node_states(topo: graph_view.Topology) -> None:
    events = [*evs("analyst", "spec_review", "qa_write"),
              event("developer_write", "error", "Run aborted: budget")]
    states = graph_view.node_states(topo, events, {}, live=True)
    assert states["analyst"] == states["qa_write"] == "done"
    assert states["developer_write"] == "error"  # running never hides an error
    assert states["make_example_tests"] == "running"
    assert states["verify"] == "pending" and states[START] == "done"
    assert states[END] == "pending"

    paused = graph_view.node_states(topo, evs("analyst"), {}, awaiting=True)
    assert paused["spec_review"] == "awaiting" and "running" not in paused.values()

    done = graph_view.node_states(topo, evs("analyst", "spec_review", *FAN_OUT, "verify",
                                            "finalize"), {})
    assert done[END] == "done" and done["developer_fix"] == "pending"
    # a node that ran before is running again in the next round
    again = graph_view.node_states(topo, evs("verify", "developer_fix"), {}, live=True)
    assert again["verify"] == "running" and again["developer_fix"] == "done"


def test_edge_counts(topo: graph_view.Topology) -> None:
    # the 65c56d15b737 run: QA fixed its tests once after a lint failure
    run = evs("analyst", "spec_review", "make_example_tests", "developer_write", "qa_write",
              "verify", "qa_fix", "verify", "finalize")
    assert graph_view.edge_counts(topo, run) == {("verify", "qa_fix"): 1}

    events = evs("analyst", "spec_review", "analyst", "spec_review", *FAN_OUT,
                 "verify", "developer_fix", "verify", "developer_fix", "qa_fix", "verify")
    events.insert(7, event("verify", "info", "second event of the same step"))
    counts = graph_view.edge_counts(topo, events)
    assert counts == {("spec_review", "analyst"): 1, ("verify", "developer_fix"): 2,
                      ("developer_fix", "qa_fix"): 1}


def test_edge_kinds_and_used_edges(topo: graph_view.Topology) -> None:
    kinds = {(e.source, e.target): graph_view.edge_kind(e) for e in topo.edges}
    exits = {pair for pair, kind in kinds.items() if kind == "exit"}
    assert exits == {("analyst", "finalize"), ("developer_fix", "finalize"),
                     ("qa_fix", "finalize")}
    main = {pair for pair, kind in kinds.items() if kind == "main"}
    assert {("analyst", "spec_review"), ("spec_review", "qa_write"), ("qa_write", "verify"),
            ("verify", "finalize")} <= main
    assert kinds[("verify", "qa_fix")] == kinds[("qa_fix", "verify")] == "loop"
    assert kinds[("spec_review", "analyst")] == "loop"

    aborted = evs("analyst", "spec_review", *FAN_OUT, "verify", "developer_fix", "finalize")
    used = graph_view.used_edges(topo, aborted)
    assert ("developer_fix", "finalize") in used and ("analyst", "finalize") not in used


def test_to_dot(topo: graph_view.Topology) -> None:
    states = graph_view.node_states(topo, evs("analyst"), {}, awaiting=True)
    dot = graph_view.to_dot(topo, states, {("verify", "developer_fix"): 2},
                            frozenset({("qa_fix", "finalize")}))
    assert dot.startswith("digraph run {") and dot.endswith("}")
    assert "rankdir=LR" in dot
    styles = graph_view.EDGE_STYLES
    fix_edge = next(line for line in dot.splitlines() if '"verify" -> "developer_fix"' in line)
    assert styles["loop_used"] in fix_edge and f"fix {graph_view.TIMES}2</font>" in fix_edge
    assert f'"developer_write" -> "verify" [{styles["main"]}];' in dot
    assert f'"verify" -> "finalize" [{styles["main"]}];' in dot
    # early exits: faint and unlabelled, normal once taken
    assert f'"analyst" -> "finalize" [{styles["exit"]}];' in dot
    assert f'"developer_fix" -> "finalize" [{styles["exit"]}];' in dot
    assert f'"qa_fix" -> "finalize" [{styles["exit_used"]}];' in dot
    done_fill = graph_view.NODE_COLORS["done"][0]
    awaiting_fill = graph_view.NODE_COLORS["awaiting"][0]
    assert f'"analyst" [label="Analyst", fillcolor="{done_fill}"' in dot
    assert f'"spec_review" [label="Spec review", fillcolor="{awaiting_fill}"' in dot
    assert dot.count("->") == len(topo.edges)


# --- summary strip -------------------------------------------------------------------


def test_badge() -> None:
    assert layout.badge({}, phase="finished", live=True) == "running"
    assert layout.badge({}, phase="awaiting_approval", live=False) == "waiting for approval"
    assert layout.badge({}, phase="interrupted", live=False) == "paused"
    assert layout.badge({"status": "passed", "outcome_reason": "all_passed"},
                        phase="finished", live=False) == "passed"
    assert layout.badge({"status": "passed", "outcome_reason": "passed_with_contested"},
                        phase="finished", live=False) == "contested"
    for status in ("failed", "aborted"):
        assert layout.badge({"status": status}, phase="finished", live=False) == "failed"
    assert set(layout.BADGE_COLORS) == {"running", "waiting for approval", "passed", "failed",
                                        "contested", "paused"}


def test_summary() -> None:
    usage = [{"node": "analyst", "model": "a", "input_tokens": 10, "output_tokens": 5,
              "latency_s": 1.25},
             {"node": "qa", "model": "q1", "input_tokens": 1, "output_tokens": 1,
              "latency_s": 2.0},
             {"node": "qa", "model": "q2", "input_tokens": 1, "output_tokens": 1,
              "latency_s": 2.0}]
    values = {"usage": usage, "attempt": 1, "max_attempts": 3}
    info = layout.summary(values, phase="interrupted", live=False)
    assert (info.badge, info.fix_round, info.tokens) == ("paused", "1/3", 19)
    assert (info.duration, info.duration_note) == ("5.2 s", "LLM time")
    assert [m.label for m in info.models] == ["Analyst · a", f"QA · q1 {layout.ARROW} q2"]
    live = layout.summary(values, phase="live", live=True, duration_s=94.4)
    assert (live.duration, live.duration_note) == ("1 m 34 s", None)


def test_format_duration_and_short_model() -> None:
    assert layout.format_duration(58.8) == "58.8 s"
    assert layout.format_duration(60) == "1 m 0 s"
    assert layout.format_duration(3601) == "60 m 1 s"
    assert layout.short_model("groq:openai/gpt-oss-20b") == "gpt-oss-20b"
    assert layout.short_model("deepseek:deepseek-flash") == "deepseek-flash"
    assert layout.short_model("plain") == "plain"


def test_strip_html_keeps_full_values() -> None:
    usage = [{"node": "qa", "model": "nvidia:nvidia/nemotron-3.5-lightning-30b-a3b",
              "input_tokens": 9000, "output_tokens": 7445, "latency_s": 58.8},
             {"node": "qa", "model": "google_genai:gemini-3.5-flash-lite", "input_tokens": 0,
              "output_tokens": 0, "latency_s": 0.0}]
    info = layout.summary({"usage": usage, "attempt": 1, "max_attempts": 3},
                          phase="finished", live=False)
    page = layout.strip_html(info)
    for text in ("Round", "Tokens", "Time", "1/3", "16,445", "58.8 s", "LLM time",
                 f"nemotron-3.5-lightning-30b-a3b {layout.ARROW} gemini-3.5-flash-lite"):
        assert text in page
    assert 'title="nvidia:nvidia/nemotron' in page  # provider names only in the tooltip
    assert ">QA</span> · nemotron" in page
    empty = layout.summary({}, phase="idle", live=False)
    assert "No model calls yet" in layout.strip_html(empty)
    odd = [{**usage[0], "node": "<b>", "model": "x:<i>"}]
    assert "<i>" not in layout.strip_html(layout.summary({"usage": odd}, phase="idle",
                                                         live=False))


# --- step feed -----------------------------------------------------------------------


def test_steps() -> None:
    values = {"request": "top words", "code": "a\nb\n"}
    long = "Verification: tests - " + "x" * 200
    events = [event("analyst", "end", "Spec ready"),
              event("developer_write", "end", "Developer wrote the first draft"),
              event("verify", "end", long, {"stage_failed": "tests"}),
              event("developer_fix", "error", "Run aborted: budget")]
    result = layout.steps(events, values)
    assert [s.agent for s in result] == ["Analyst", "Developer", "Verification", "Developer"]
    assert [s.state for s in result] == ["done", "done", "failed", "failed"]
    assert result[0].icon == layout.STEP_ICONS["done"]
    assert result[-1].failed and not result[0].failed
    clock = datetime.fromtimestamp(events[0]["ts"]).strftime("%H:%M:%S")
    assert result[0].label == f"Analyst · Spec ready · {clock}"
    assert result[1].line == "wrote the first draft"
    assert len(result[2].line) == layout.STEP_LINE_LIMIT and result[2].line.endswith("…")
    assert result[2].details[0].startswith("tests failed, xxx")  # full text inside
    # the agent's inputs and output go on its latest step only
    assert result[1].details == [] and "solution.py: 2 lines" in result[3].details
    assert result[0].details == ["Request: top words"]


def test_step_messages_of_the_real_run() -> None:
    # events of 65c56d15b737
    lint = event("verify", "end", "Verification: lint - verification stopped at the 'lint' "
                 "stage", {"stage_failed": "lint", "passed": 0, "failed": 0})
    passed = event("verify", "end", "Verification: all passed - examples ✓, 10/10 tests "
                   "passed", {"stage_failed": None, "passed": 15, "failed": 0})
    skipped = event("spec_review", "info", "Spec approval skipped")
    qa = event("qa_fix", "end", "QA updated the tests")
    # steps() orders by timestamp; give the events the order of the real run explicitly
    # (created back to back, their clock timestamps tie on Windows but not on Linux)
    ordered = [Event(**{**e, "ts": float(i)})  # type: ignore[typeddict-item]
               for i, e in enumerate([skipped, lint, qa, passed])]
    result = layout.steps(ordered, {})
    assert [s.line for s in result] == [
        "Spec approval skipped", "lint failed, stopped at 'lint'", "updated the tests",
        "all passed, examples ✓, 10/10 tests passed"]
    assert [s.agent for s in result] == ["Analyst", "Verification", "QA", "Verification"]
    assert [s.state for s in result] == ["info", "failed", "done", "done"]
    assert result[0].icon == layout.STEP_ICONS["info"]
    assert layout.step_message(event("finalize", "end", "All tests passed"),
                               "Result") == "All tests passed"


def test_steps_follow_time_not_merge_order() -> None:
    early, late = event("make_example_tests", "end", "a"), event("developer_write", "end", "b")
    late["ts"], early["ts"] = 20.0, 10.0
    assert [s.node for s in layout.steps([late, early], {})] == ["make_example_tests",
                                                                  "developer_write"]


# --- workspace tabs ------------------------------------------------------------------


def test_tabs_are_defined_once() -> None:
    assert layout.TABS == ("Spec", "Code", "Tests", "Verification", "Diff", "Prompts", "Result")


def test_spec_sections_skip_empty_parts() -> None:
    spec = sample_spec()
    titles = [s.title for s in layout.spec_sections(spec)]
    assert titles[:2] == ["Signature", "Description"]
    assert {"Parameters", "Returns", "Examples", "Edge cases"} <= set(titles)

    bare = spec.model_copy(update={"params": [], "assumptions": [], "docstring": " "})
    sections = {s.title: s for s in layout.spec_sections(bare)}
    assert sections["Parameters"].kind == "text"
    assert sections["Parameters"].body == "No parameters"
    assert "Assumptions" not in sections and "Description" not in sections

    rows = layout.example_rows(spec)
    assert rows[2]["Result"] == "raises ValueError"
    assert layout.edge_case_rows(spec)[0]["Edge case"] == "empty text"
    assert layout.param_rows(spec)[0]["Parameter"] == spec.params[0].name


NUMPY_DOC = '''"""Convert an integer to a Roman numeral.

    Uses the standard subtractive notation.

    Parameters
    ----------
    number : int
        Between 1 and 3999.

    Returns
    -------
    str
        The numeral.
    """'''
GOOGLE_DOC = """Count the words of a text.

Splits on whitespace.

Args:
    text: The text.

Returns:
    The counts.
"""


@pytest.mark.parametrize(("doc", "expected"), [
    (NUMPY_DOC, "Convert an integer to a Roman numeral.\n\nUses the standard subtractive "
                "notation."),
    (GOOGLE_DOC, "Count the words of a text.\n\nSplits on whitespace."),
    ('"""Return the sum."""', "Return the sum."),
    ("r'''Raw one.'''", "Raw one."),
    ("Unquoted text.", "Unquoted text."),
    ("Check it.\n\n:param x: value\n:returns: flag", "Check it."),
    ("Square it.\n\n>>> square(2)\n4", "Square it."),
    ("", ""),
    ('""" """', ""),
    ("Parameters\n----------\nx : int", ""),
])
def test_docstring_description(doc: str, expected: str) -> None:
    assert layout.docstring_description(doc) == expected


def test_spec_description_is_only_the_prose() -> None:
    spec = sample_spec().model_copy(update={"docstring": NUMPY_DOC})
    section = next(s for s in layout.spec_sections(spec) if s.title == "Description")
    assert '"""' not in section.body and "----" not in section.body
    assert "Parameters" not in section.body and "Returns" not in section.body


def test_shown_spec_prefers_the_pending_one() -> None:
    spec = sample_spec()
    revised = spec.model_copy(update={"title": "Revised"})
    values = {"spec": spec.model_dump()}
    assert layout.shown_spec(values, None) == spec
    shown = layout.shown_spec(values, {"spec": revised.model_dump(), "revision": 1})
    assert shown is not None and shown.title == "Revised"
    assert layout.shown_spec({}, None) is None


def test_workspace_files() -> None:
    values: dict[str, Any] = {"code": "v2", "tests": "t2", "example_tests": ""}
    assert layout.workspace_files(values) == {SOLUTION_FILE: "v2", TESTS_FILE: "t2"}
    values["final"] = {"code": "v1", "tests": "t1", "example_tests": "e1"}
    assert layout.workspace_files(values) == {SOLUTION_FILE: "v1", TESTS_FILE: "t1",
                                              EXAMPLES_FILE: "e1"}
