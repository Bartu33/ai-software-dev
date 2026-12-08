"""Welcome, empty and error states of the page (UI_DESIGN.md §5.18)."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.ui import layout
from tests.test_streamlit_app import app, texts  # noqa: F401 - the fixture


def test_every_empty_tab_says_what_comes_next() -> None:
    for name in ("Spec", "Verification", "Diff", "Result",
                 SOLUTION_FILE, TESTS_FILE, EXAMPLES_FILE):
        text = layout.EMPTY_STATES[name]
        assert len(text.split(". ")) >= 2, name  # what it is, then what happens


def test_abort_hints() -> None:
    assert "token budget" in layout.abort_hint({"reason": "budget_exceeded"})
    assert layout.abort_hint({"reason": "all_models_failed", "transient": True}) \
        == layout.TRANSIENT_HINT
    assert "models ping" in layout.abort_hint({"reason": "all_models_failed"})
    assert "Prompts tab" in layout.abort_hint({"reason": "invalid_agent_output"})
    assert layout.abort_hint({}) == layout.DEFAULT_ABORT_HINT


def test_welcome_card_parts() -> None:
    head = layout.welcome_head_html("data:image/png;base64,AAAA")
    assert '<img class="dt-welcome-logo" src="data:image/png;base64,AAAA"' in head
    assert layout.WELCOME_TITLE in head and "<img" not in layout.welcome_head_html(None)
    team_part = layout.welcome_team_html({"qa": "data:image/png;base64,QQ"})
    assert team_part.count('class="dt-welcome-member"') == len(layout.WELCOME_TEAM)
    assert 'src="data:image/png;base64,QQ"' in team_part  # QA has a picture
    assert 'aria-hidden="true">A</span>' in team_part  # the others fall back to initials
    assert "writes the tests" in team_part and layout.WELCOME_TRY in team_part
    assert "sidebar" in layout.WELCOME_NOTE
    labels = [label for label, _ in layout.EXAMPLES]
    assert len(set(labels)) == len(labels) and all(len(label) <= 26 for label in labels)


def test_example_fills_the_request_box_and_runs(app: AppTest) -> None:  # noqa: F811
    app.run()
    assert not app.exception
    assert layout.WELCOME_TITLE in texts(app)
    assert any("sidebar" in i.value for i in app.info)
    label, example = layout.EXAMPLES[3]
    next(b for b in app.button if b.label == label).click()
    app.run()
    assert app.sidebar.text_area[0].value == example
    assert "run_id" not in app.session_state  # an example only fills the box
    next(b for b in app.button if b.label == "Run").click()
    app.run()
    assert not app.exception and "run_id" in app.session_state


def test_legend_names_every_node_state() -> None:
    page = layout.legend_html()
    for state, text in layout.LEGEND:
        assert f"dt-legend-dot--{state}" in page and text in page
    assert "fix, dispute and revise rounds" in page


def test_motion_respects_reduced_motion() -> None:
    from devteam.ui import theme

    css = theme.css()
    assert "@keyframes dt-breathe" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
