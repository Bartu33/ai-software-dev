"""Team strip (UI_DESIGN.md §6, §12.6): card states come from the graph's node states."""

from __future__ import annotations

from pathlib import Path

from devteam.events import event
from devteam.graph import build_graph
from devteam.settings import Settings
from devteam.ui import graph_view, layout, team, theme
from tests.test_ui import fake_deps

APP = Path(__file__).resolve().parents[1] / "app"


def test_role_states_group_the_nodes_of_a_role() -> None:
    assert team.role_states({}) == {"analyst": "pending", "developer": "pending",
                                    "qa": "pending"}
    states = {"analyst": "done", "spec_review": "awaiting", "developer_write": "pending"}
    assert team.role_states(states)["analyst"] == "awaiting"
    # parallel drafts: Developer and QA both work
    both = {"analyst": "done", "spec_review": "done", "developer_write": "running",
            "qa_write": "running", "make_example_tests": "running"}
    assert team.role_states(both) == {"analyst": "done", "developer": "running",
                                      "qa": "running"}
    fix = {"developer_write": "done", "developer_fix": "running"}
    assert team.role_states(fix)["developer"] == "running"
    failed = {"developer_write": "done", "developer_fix": "error"}
    assert team.role_states(failed)["developer"] == "error"


def test_unknown_nodes_are_ignored() -> None:
    states = {"documenter": "running", "reviewer": "error", "qa_write": "done"}
    assert team.role_states(states) == {"analyst": "pending", "developer": "pending",
                                        "qa": "done"}


def test_cards_show_the_models_of_each_role() -> None:
    usage = [{"node": "qa", "model": "nvidia:nvidia/nemotron", "input_tokens": 1,
              "output_tokens": 1, "latency_s": 1.0},
             {"node": "qa", "model": "google_genai:gemini-3.5-flash-lite", "input_tokens": 1,
              "output_tokens": 1, "latency_s": 1.0}]
    cards = {c.role: c for c in team.cards({"qa_write": "done"}, usage)}
    assert [c.name for c in cards.values()] == ["Analyst", "Developer", "QA"]
    assert cards["qa"].models == f"nemotron {layout.ARROW} gemini-3.5-flash-lite"
    assert cards["qa"].full.startswith("nvidia:nvidia/nemotron")
    assert cards["analyst"].models == team.NO_MODEL and cards["analyst"].full == ""
    assert cards["qa"].status == "✓ Done"


def test_every_state_has_a_word_an_icon_and_a_style() -> None:
    css = theme.css()
    for state in team.STATUS_TEXT:
        assert team.STATUS_ICON[state] and team.STATUS_TEXT[state]
        assert f".dt-agent--{state}" in css


def test_card_html_escapes_and_falls_back_to_the_initial() -> None:
    usage = [{"node": "developer", "model": "x:<b>bad</b>", "input_tokens": 1,
              "output_tokens": 1, "latency_s": 1.0}]
    cards = team.cards({"developer_write": "running"}, usage)
    page = team.strip_html(cards, {"analyst": "data:image/png;base64,AAAA"})
    assert "<b>bad</b>" not in page and "&lt;b&gt;" in page
    assert '<img src="data:image/png;base64,AAAA" alt="Analyst"' in page
    assert 'class="dt-avatar-initial" aria-hidden="true">D</span>' in page  # no picture
    assert 'class="dt-agent dt-agent--running"' in page
    assert 'aria-label="Developer: Working…"' in page
    assert page.count('role="listitem"') == len(team.ROLE_ORDER)
    assert 'class="dt-models"' in page


def test_avatar_files_exist_for_every_role() -> None:
    for role in team.ROLE_ORDER:
        assert (APP / "assets" / "avatars" / f"{role}.png").is_file()


def test_graph_and_cards_agree(tmp_path: Path) -> None:
    """One source of truth: a card is running exactly when one of its nodes is."""
    settings = Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})
    topo = graph_view.topology(build_graph(fake_deps(settings)).get_graph())
    events = [event("analyst", "end", "Analyst: Spec ready"),
              event("spec_review", "end", "approved")]
    values = {"spec": {"function_name": "f"}, "examples_trusted": True}
    states = graph_view.node_states(topo, events, values, live=True)
    cards = team.role_states(states)
    for role, nodes in team.ROLE_NODES.items():
        assert (cards[role] == "running") == any(states.get(n) == "running" for n in nodes)
    assert cards == {"analyst": "done", "developer": "running", "qa": "running"}


def test_metrics_html_keeps_the_strip_metrics() -> None:
    info = layout.summary({"attempt": 1, "max_attempts": 3}, phase="finished", live=False)
    metrics = layout.metrics_html(info)
    assert '<div class="dt-label">Round</div>' in metrics and "1/3" in metrics
    assert "dt-models" not in metrics  # models are on the agent cards
    top = layout.top_html(info, team.strip_html(team.cards({}, []), {}))
    assert top.startswith('<div class="dt-top">') and 'class="dt-team"' in top
    assert layout.hint_html("<x>") == '<div class="dt-hint" role="status">&lt;x&gt;</div>'


# --- progress row (§5.12) ------------------------------------------------------------


def test_progress_follows_the_node_states() -> None:
    assert [s.state for s in layout.progress({}, {})] == ["pending"] * 5
    states = {"analyst": "done", "spec_review": "awaiting"}
    steps = layout.progress(states, {})
    assert [(s.name, s.state) for s in steps[:3]] == [
        ("Spec", "done"), ("Approval", "awaiting"), ("Code + tests", "pending")]
    # two of the three drafts done: the stage is not done yet
    partial = {"developer_write": "done", "qa_write": "done", "make_example_tests": "pending"}
    assert layout.progress(partial, {})[2].state == "pending"
    fix = {"verify": "done", "developer_fix": "running"}
    verify = layout.progress(fix, {"attempt": 1, "max_attempts": 3})[3]
    assert (verify.state, verify.note) == ("running", "round 1/3")
    aborted = {"finalize": "error"}
    assert layout.progress(aborted, {})[4].state == "error"
    auto = layout.progress({"spec_review": "done"}, {"mode": "auto"})[1]
    assert auto.note == "skipped"


def test_progress_html_marks_the_current_step() -> None:
    steps = layout.progress({"analyst": "done", "spec_review": "awaiting"}, {})
    page = layout.progress_html(steps)
    assert page.startswith('<ol class="dt-progress" aria-label="Progress">')
    assert page.count("<li") == len(layout.FLOW_STAGES)
    assert page.count('aria-current="step"') == 1
    assert 'class="dt-step dt-step--done"' in page and "(done)" in page
    for state in ("pending", "running", "done", "error", "awaiting"):
        assert f".dt-step--{state}" in theme.css() or state == "pending"


def test_graph_cards_and_progress_agree(tmp_path: Path) -> None:
    """The graph, the agent cards and the progress row show the same moment."""
    settings = Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})
    topo = graph_view.topology(build_graph(fake_deps(settings)).get_graph())
    events = [event("analyst", "end", "Analyst: Spec ready"),
              event("spec_review", "end", "approved")]
    states = graph_view.node_states(topo, events, {"spec": {"function_name": "f"}},
                                    live=True)
    steps = {s.name: s.state for s in layout.progress(states, {})}
    cards = team.role_states(states)
    assert steps["Code + tests"] == "running"
    assert cards["developer"] == cards["qa"] == "running"
    assert steps["Spec"] == cards["analyst"] == "done"


def test_cards_say_what_each_agent_does() -> None:
    page = team.strip_html(team.cards({}, []), {})
    for role in team.ROLE_ORDER:
        assert team.ROLE_JOBS[role] in page
    assert page.count('class="dt-agent-job"') == len(team.ROLE_ORDER)


def test_run_header_names_the_run_and_its_phase() -> None:
    values = {"run_id": "abc", "mode": "interactive", "request": "top  words\nplease"}
    page = layout.run_header_html(values, phase="awaiting_approval")
    assert 'role="heading" aria-level="1">top words please</div>' in page
    assert "Run abc · spec approval on · waiting for your approval" in page
    titled = {**values, "spec": {"title": "Most <b>frequent</b> words"}, "mode": "auto"}
    page = layout.run_header_html(titled, phase="finished")
    assert "Most &lt;b&gt;frequent&lt;/b&gt; words" in page and "spec approval off" in page
    assert layout.run_title({}) == "New run"
