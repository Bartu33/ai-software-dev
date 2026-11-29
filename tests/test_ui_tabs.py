"""Phase 5b page logic without Streamlit: Diff tab, Prompts tab, History page."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.session import Session
from devteam.settings import Settings
from devteam.testing.fakes import SOLUTION_V1, SOLUTION_V2
from devteam.ui import diffs, flow, history, prompts
from tests.test_ui import fake_deps


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})


# --- Diff tab ------------------------------------------------------------------------


def test_fix_round_shows_the_developer_change_against_the_first_draft(
        settings: Settings) -> None:
    session = Session(fake_deps(settings, fail_first=True), settings)
    session.start("top words", mode="auto", run_id="d1", on_event=lambda e: None,
                  ask_spec=flow.pause)

    found = diffs.rounds(session.snapshots("d1"))
    assert [r.number for r in found] == [0, 1]
    draft, fix = found
    assert draft.title == "Round 0 · first draft"
    assert [c.file for c in draft.changes] == [SOLUTION_FILE, TESTS_FILE, EXAMPLES_FILE]
    assert [c.author for c in draft.changes] == ["Developer", "QA", "Example tests"]
    assert draft.changes[0].removed == 0 and draft.changes[0].added > 0

    assert fix.title == "Round 1 · Developer fix (after: 1 test failed)"
    (change,) = fix.changes
    assert change.file == SOLUTION_FILE and change.author == "Developer fix"
    expected, added, removed = diffs.unified(SOLUTION_V1, SOLUTION_V2, SOLUTION_FILE)
    assert change.diff == expected and (change.added, change.removed) == (added, removed)
    assert change.diff.startswith(f"--- a/{SOLUTION_FILE}\n+++ b/{SOLUTION_FILE}")
    assert change.header == f"{SOLUTION_FILE} · Developer fix · +{added} -{removed}"


def snap(attempt: int, code: str = "", tests: str = "", report: Mapping[str, object] | None = None,
         ) -> dict[str, object]:
    return {"attempt": attempt, "code": code, "tests": tests, "example_tests": "ex",
            "report": report}


def test_dispute_round_lists_both_authors_and_an_empty_round_is_kept() -> None:
    lint = {"stage_failed": "lint", "tests": []}
    found = diffs.rounds([
        {"request": "x"},  # before anything was written
        snap(0, "a\n", "t\n"),
        snap(0, "a\n", "t\n", report=lint),
        snap(1, "b\n", "t\n", report=lint),  # developer_fix
        snap(1, "b\n", "u\n", report=lint),  # qa_fix after the dispute, same round
        snap(2, "b\n", "u\n", report={"stage_failed": "tests",
                                      "tests": [{"outcome": "failed"}] * 2}),
    ])
    assert [r.title for r in found] == [
        "Round 0 · first draft",
        "Round 1 · Developer fix + QA fix (after: lint failed)",
        "Round 2 · no file changed (after: 2 tests failed)",
    ]
    assert [c.author for c in found[1].changes] == ["Developer fix", "QA fix"]
    assert found[2].changes == []


def test_no_rounds_before_the_first_draft() -> None:
    assert diffs.rounds([]) == []
    assert diffs.rounds([{"request": "x", "spec": {}}]) == []
    assert diffs.trigger(None) is None
    assert diffs.trigger({"stage_failed": "timeout"}) == "timeout failed"


# --- Prompts tab ---------------------------------------------------------------------


CALL = {
    "seq": 3, "node": "developer_fix", "call": "repair", "attempt": 1,
    "model": "deepseek:deepseek-flash", "structured_method": "json_mode",
    "schema": "CodeArtifact", "outcome": "accepted", "input_tokens": 1200,
    "output_tokens": 300, "latency_s": 9.5, "duration_s": 12.25,
    "fallbacks": [{"model": "groq:openai/gpt-oss-120b", "outcome": "failed",
                   "reason": "429 rate limit"}],
    "messages": [{"role": "system", "content": "You are a developer."},
                 {"role": "user", "content": "Fix the code."}],
    "response": {"content": '{"code": "x"}', "tool_calls": [], "finish_reason": "stop"},
    "parsed": {"code": "x"}, "problems": None, "error": None,
}


def test_call_view_has_the_full_prompt_answer_and_details() -> None:
    (view,) = prompts.call_views([CALL])
    assert view.title == ("#3 · Developer fix · repair · deepseek-flash · 1,500 tokens · "
                          "12.2 s · ✓")
    assert [(m.role, m.content) for m in view.messages] == [
        ("system", "You are a developer."), ("user", "Fix the code.")]
    assert view.response == '{"code": "x"}' and not view.failed
    assert "Model: deepseek:deepseek-flash (json_mode), schema CodeArtifact" in view.meta
    assert "Fix rounds before this call: 1" in view.meta
    assert any("model answered in 9.5 s" in line for line in view.meta)
    assert "Tried first: groq:openai/gpt-oss-120b: failed, 429 rate limit" in view.meta


def test_tool_call_answers_and_errors() -> None:
    tool = {**CALL, "response": {"content": "", "tool_calls": [
        {"name": "CodeArtifact", "args": {"code": "y"}}]}}
    assert prompts.call_views([tool])[0].response.startswith("CodeArtifact:\n{")

    failed = {**CALL, "model": None, "outcome": "error", "response": None, "parsed": None,
              "error": "AllModelsFailed: developer: no model in the chain answered"}
    (view,) = prompts.call_views([failed])
    assert view.failed and view.error and view.response == ""
    assert "no model" in view.title and view.title.endswith("✗ error")

    rejected = {**CALL, "call": "first", "outcome": "rejected", "problems": "- bad import"}
    (view,) = prompts.call_views([rejected])
    assert view.failed and view.problems == "- bad import" and "repair" not in view.title


# --- History page --------------------------------------------------------------------


RUNS = [
    {"run_id": "b2", "created": "2026-11-28T16:08:55+00:00",
     "updated": "2026-11-28T16:10:29+00:00", "request": "roman   numerals",
     "status": "passed", "attempts": 1, "tokens": 16445,
     "models": {"analyst": ["groq:openai/gpt-oss-20b"],
                "qa": ["nvidia:nvidia/nemotron-x", "google_genai:gemini-3.5-flash-lite"]}},
    {"run_id": "a1", "created": "2026-11-28T15:00:00+00:00", "request": "fib",
     "status": "waiting_for_approval", "duration_s": 12.3},
]


def test_history_rows_show_the_run_json_fields() -> None:
    first, second = history.rows(RUNS)
    assert (first.run_id, first.request, first.status, first.rounds, first.tokens) == (
        "b2", "roman numerals", "passed", 1, 16445)
    assert first.duration == "1 m 34 s"  # no stored time: created -> updated
    assert first.models == "gpt-oss-20b, nemotron-x, gemini-3.5-flash-lite"
    assert len(first.created) == 16 and first.created.startswith("2026-11-28")
    assert (second.duration, second.rounds, second.tokens, second.models) == (
        "12.3 s", 0, 0, "")
    assert list(first.as_dict()) == ["Run", "Created", "Status", "Rounds", "Tokens", "Time",
                                     "Request", "Models"]


def test_history_filter_by_status() -> None:
    assert history.statuses(RUNS) == ["all", "passed", "waiting_for_approval"]
    assert [r.run_id for r in history.rows(RUNS, "passed")] == ["b2"]
    assert history.rows(RUNS, "failed") == []


# --- Session additions ---------------------------------------------------------------


def test_run_json_keeps_the_run_time_across_a_pause(settings: Settings) -> None:
    session = Session(fake_deps(settings), settings)
    session.start("top words", mode="interactive", run_id="t1", on_event=lambda e: None,
                  ask_spec=flow.pause)
    paused = session.store.load_meta("t1")
    assert paused is not None and paused["duration_s"] >= 0
    session.resume("t1", ask_spec=flow.answer_once(flow.approve()), on_event=lambda e: None)
    done = session.store.load_meta("t1")
    assert done is not None and done["status"] == "passed"
    assert done["duration_s"] >= paused["duration_s"]
    assert history.rows([done])[0].duration.endswith(" s")
    snapshots = session.snapshots("t1")
    assert snapshots[0].get("code") is None and snapshots[-1]["final"] is not None


def test_content_blocks_are_shown_as_text() -> None:
    blocks = '[{"type": "text", "text": "{\\"a\\": "}, {"type": "text", "text": "1}"}]'
    view = prompts.call_views([{**CALL, "response": {"content": blocks, "tool_calls": []}}])
    assert view[0].response == '{"a": 1}'
    assert prompts.response_text({"content": "[1, 2]"}) == "[1, 2]"
