"""Smoke test of the Streamlit page (Phase 5a) with fake agents, via streamlit's AppTest."""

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
from devteam.ui import flow, graph_view, layout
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
