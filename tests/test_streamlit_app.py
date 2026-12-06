"""Smoke test of the Streamlit pages (Phase 5a, 5b) with fake agents, via streamlit's AppTest."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from devteam import cli
from devteam.ports import Deps
from devteam.session import Session
from devteam.settings import Settings, load_settings
from devteam.state import Event
from devteam.store import RunStore
from devteam.ui import flow, graph_view, layout, prompts
from tests.test_ui import fake_deps

APP = Path(__file__).resolve().parents[1] / "app" / "main.py"


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AppTest:
    config = tmp_path / "config.yaml"
    config.write_text(f'output:\n  runs_dir: "{(tmp_path / "runs").as_posix()}"\n',
                      encoding="utf-8")
    monkeypatch.setenv("DEVTEAM_CONFIG", str(config))
    built: list[Deps] = []

    def make_deps(settings: Settings) -> Deps:
        built.append(fake_deps(settings, fail_first=True))
        return built[-1]

    monkeypatch.setattr(cli, "make_deps", make_deps)
    st.cache_resource.clear()  # a session cached by another test points elsewhere
    return AppTest.from_file(str(APP), default_timeout=30)


def click(at: AppTest, label: str) -> None:
    next(b for b in at.button if b.label == label).click()
    at.run()
    assert not at.exception


def texts(at: AppTest) -> str:
    parts = [e.value for e in (*at.markdown, *at.text, *at.caption, *at.success, *at.error)]
    return "\n".join(str(p) for p in parts)


def dot(at: AppTest) -> str:
    charts = at.get("graphviz_chart")
    assert len(charts) == 1
    return str(charts[0].proto.spec)


def steps(at: AppTest) -> list[str]:
    return [str(s.label) for s in at.expander]


def step_icons(at: AppTest) -> list[str]:
    return [str(s.icon) for s in at.expander]


def start(at: AppTest, *, approval: bool) -> None:
    at.run()
    assert not at.exception
    at.sidebar.text_area[0].input("top words")
    at.sidebar.toggle[0].set_value(approval)
    click(at, "Run")


def test_approve_flow(app: AppTest) -> None:
    start(app, approval=True)
    run_id = app.session_state["run_id"]
    assert app.query_params["run"] == run_id  # a reload finds the run
    assert [t.label for t in app.tabs] == list(layout.TABS)
    assert "Spec approval" in [h.value for h in app.subheader]
    assert ":yellow-badge[waiting for approval]" in texts(app)
    assert app.warning and "Spec tab" in app.warning[0].value
    awaiting = graph_view.NODE_COLORS["awaiting"][0]
    assert f'"spec_review" [label="Spec review", fillcolor="{awaiting}"' in dot(app)
    assert f"Run {run_id}" in texts(app)  # sidebar

    click(app, "Approve")
    assert "Spec approval" not in [h.value for h in app.subheader]
    assert app.success and "passed" in app.success[0].value
    shown = texts(app)
    assert ":green-badge[passed]" in shown and "✓ syntax" in shown
    assert f"fix {graph_view.TIMES}1</font>" in dot(app)  # the fake developer fixes once
    assert '<div class="dt-label">Round</div>' in shown and 'class="dt-models"' in shown
    labels, icons = steps(app), step_icons(app)
    assert labels[0].startswith("Analyst · Spec ready")
    assert any(label.startswith("Developer · fixed the code") for label in labels)
    failed = [label for label, icon in zip(labels, icons, strict=True)
              if icon == layout.STEP_ICONS["failed"]]
    assert failed and failed[0].startswith("Verification · ")
    assert not any(label.startswith(("✓", "✗", "·")) for label in labels)
    assert len(app.code) >= 4  # signature, solution.py, test_solution.py, test_examples.py


def test_reload_keeps_the_paused_run(app: AppTest) -> None:
    start(app, approval=True)
    run_id = app.session_state["run_id"]

    reloaded = AppTest.from_file(str(APP), default_timeout=30)  # a new browser session
    reloaded.query_params["run"] = run_id
    reloaded.run()
    assert not reloaded.exception
    assert "Spec approval" in [h.value for h in reloaded.subheader]
    assert steps(reloaded) == steps(app)


def test_revise_needs_feedback_then_asks_again(app: AppTest) -> None:
    start(app, approval=True)
    click(app, "Revise")
    assert any("should change" in w.value for w in app.warning)


def test_without_approval_runs_to_the_end(app: AppTest) -> None:
    start(app, approval=False)
    assert "Spec approval" not in [h.value for h in app.subheader]
    assert app.success and "passed" in app.success[0].value
    assert "waiting for approval" not in texts(app)


def test_empty_page_and_empty_request(app: AppTest) -> None:
    app.run()
    assert any("sidebar" in i.value for i in app.info)
    click(app, "Run")
    assert any("request first" in w.value for w in app.warning)
    assert "run_id" not in app.session_state


def test_interrupted_run_shows_paused_and_continues(app: AppTest) -> None:
    settings = load_settings(os.environ["DEVTEAM_CONFIG"])
    session = Session(fake_deps(settings), settings)

    def stop(e: Event) -> None:
        if e["node"] == "make_example_tests":
            raise KeyboardInterrupt  # what a click during the stream does

    with pytest.raises(KeyboardInterrupt):
        session.start("top words", mode="auto", run_id="cut1", on_event=stop,
                      ask_spec=flow.pause)
    app.query_params["run"] = "cut1"
    app.run()
    assert not app.exception
    assert ":gray-badge[paused]" in texts(app)
    assert any("stopped before it finished" in i.value for i in app.info)
    click(app, "Continue")
    assert ":green-badge[passed]" in texts(app)


# --- Phase 5b: Diff and Prompts tabs, History page ------------------------------------


def runs_dir() -> Path:
    return Path(load_settings(os.environ["DEVTEAM_CONFIG"]).output.runs_dir)


def test_diff_tab_shows_the_fix_round(app: AppTest) -> None:
    start(app, approval=False)
    rounds = next(s for s in app.selectbox if s.label == "Round")
    assert rounds.options == ["Round 0 · first draft",
                              "Round 1 · Developer fix (after: 1 test failed)"]
    assert rounds.value == 1  # the latest round is shown first
    diff_blocks = [c for c in app.code if c.language == "diff"]
    assert len(diff_blocks) == 1 and diff_blocks[0].value.startswith("--- a/solution.py")
    assert "**solution.py · Developer fix ·" in texts(app)

    rounds.set_value(0)
    app.run()
    assert len([c for c in app.code if c.language == "diff"]) == 3  # three new files


def test_prompts_tab_without_and_with_a_call_log(app: AppTest) -> None:
    start(app, approval=False)
    run_id = app.session_state["run_id"]
    assert prompts.NO_LOG in texts(app)

    RunStore(runs_dir()).write_llm_call(run_id, {
        "node": "analyst", "call": "first", "model": "groq:openai/gpt-oss-20b",
        "structured_method": "json_schema", "schema": "Spec", "outcome": "accepted",
        "input_tokens": 10, "output_tokens": 5, "duration_s": 1.0, "fallbacks": [],
        "messages": [{"role": "system", "content": "You are the analyst."},
                     {"role": "user", "content": "top words"}],
        "response": {"content": '{"title": "Top words"}', "tool_calls": []},
        "parsed": {"title": "Top words"}})
    app.run()
    assert not app.exception
    assert prompts.NO_LOG not in texts(app)
    titles = steps(app)
    assert "#1 · Analyst · gpt-oss-20b · 15 tokens · 1.0 s · ✓" in titles
    shown = [c.value for c in app.code]
    assert "You are the analyst." in shown and '{"title": "Top words"}' in shown


def test_history_page_lists_filters_and_opens_a_run(app: AppTest) -> None:
    start(app, approval=False)
    run_id = app.session_state["run_id"]
    click(app, "New run")
    assert "run_id" not in app.session_state

    app.switch_page("history.py")
    app.run()
    assert not app.exception
    assert app.title[0].value == "Run history"
    table = app.dataframe[0].value
    assert list(table["Run"]) == [run_id] and list(table["Status"]) == ["passed"]
    assert list(table["Rounds"]) == [1] and table["Tokens"][0] == 0  # fake agents

    status = next(s for s in app.selectbox if s.label == "Status")
    assert status.options == ["all", "passed"]
    status.set_value("passed")
    app.run()
    assert len(app.dataframe[0].value) == 1

    opener = next(s for s in app.selectbox if s.label == "Open a run")
    assert opener.value == run_id
    next(b for b in app.button if b.label == "Open").click()
    app.run()
    assert not app.exception
    assert app.session_state["run_id"] == run_id
    assert app.query_params["run"] == run_id
    assert ":green-badge[passed]" in texts(app)  # back on the Run page with that run


def test_history_page_without_runs(app: AppTest) -> None:
    app.switch_page("history.py")
    app.run()
    assert not app.exception
    assert any("No runs yet" in i.value for i in app.info)


def test_unusable_sandbox_shows_a_short_error(monkeypatch: pytest.MonkeyPatch,
                                               tmp_path: Path) -> None:
    from devteam.execution.sandbox import SandboxUnavailable

    config = tmp_path / "config.yaml"
    config.write_text(f'output:\n  runs_dir: "{(tmp_path / "runs").as_posix()}"\n',
                      encoding="utf-8")
    monkeypatch.setenv("DEVTEAM_CONFIG", str(config))

    def no_docker(settings: Settings) -> Deps:
        raise SandboxUnavailable("Cannot reach Docker. Start Docker Desktop and try again.")

    monkeypatch.setattr(cli, "make_deps", no_docker)
    st.cache_resource.clear()
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    assert not at.exception
    assert any("Start Docker Desktop" in str(e.value) for e in at.error)
