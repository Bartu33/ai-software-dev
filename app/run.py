"""Run page of the Streamlit app (design §10.2); `app/main.py` is the entry point.

The page only draws: runs are driven by `devteam.session.Session`, the flow and the panel
contents come from `devteam.ui`. `DEVTEAM_CONFIG` selects another config.yaml.

Layout: summary strip and live graph on top, then the step feed (left) and the workspace
tabs (right). The sidebar starts runs. `?run=<run_id>` opens a run (the History page
links here that way).
"""

from __future__ import annotations

import base64
import io
import itertools
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import streamlit as st

from devteam import cli
from devteam.execution.sandbox import SandboxUnavailable
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.session import RunResult, Session
from devteam.settings import load_settings
from devteam.ui import (
    avatars,
    diffs,
    flow,
    graph_view,
    layout,
    panels,
    prompts,
    report,
    team,
    theme,
)

STAGE_ICONS = theme.STAGE_ICONS
REQUEST_PREVIEW = 120
REQUEST_KEY = "ui_request"  # UI-only state (§1.3): the request box, filled by an example
ASSETS = Path(__file__).resolve().parent / "assets"
AVATARS = ASSETS / "avatars"
AVATAR_PIXELS = 112  # twice the drawn size, for sharp edges on HiDPI screens


@st.cache_resource
def get_session(config: str) -> Session:
    # cli.make_session builds the real agents; the tests swap cli.make_deps for fakes
    return cli.make_session(load_settings(config))


def _png_uri(path: Path, pixels: int) -> str | None:
    """A PNG as a small data URI, or None when the file is missing or broken (§6.4)."""
    from PIL import Image

    try:
        with Image.open(path) as image:
            small = image.convert("RGBA").resize((pixels, pixels))
        buffer = io.BytesIO()
        small.save(buffer, format="PNG", optimize=True)
    except (OSError, ValueError):
        return None
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


@st.cache_resource
def avatar_uris() -> dict[str, str]:
    """Role -> avatar as a data URI, read once; a missing file shows the role's initial."""
    uris = {role: _png_uri(AVATARS / f"{role}.png", AVATAR_PIXELS) for role in team.ROLE_ORDER}
    return {role: uri for role, uri in uris.items() if uri}


@st.cache_resource
def logo_uri(name: str) -> str | None:
    return _png_uri(ASSETS / "logo" / name, AVATAR_PIXELS)


STEP_PICTURE_WIDTH = 28  # px on the page; the PNG is 64 px


@st.cache_resource
def step_picture(group: str) -> bytes | None:
    """Picture of a step group (agent avatar or logo), made once per group."""
    path = avatars.picture_for(group, AVATARS, ASSETS / "logo" / theme.LIGHT.logo)
    return avatars.step_png(path)


_cards = itertools.count()


def card() -> Any:
    """A bordered container keyed `dt_card_*`, drawn white on the gray page. Every call gets
    a new key: a streaming run redraws the same card many times in one script run."""
    return st.container(border=True, key=f"dt_card_{next(_cards)}")


def config_path() -> str:
    return os.environ.get("DEVTEAM_CONFIG", "config.yaml")


# --- run id: kept in the session and in the URL, so a reload finds the run -----------


def current_run_id() -> str | None:
    run_id = st.session_state.get("run_id") or st.query_params.get("run")
    if run_id and st.query_params.get("run") != run_id:
        st.query_params["run"] = run_id  # back from another page: keep the URL reloadable
    return str(run_id) if run_id else None


def set_run_id(run_id: str | None) -> None:
    if run_id is None:
        st.session_state.pop("run_id", None)
        st.query_params.clear()
    else:
        st.session_state["run_id"] = run_id
        st.query_params["run"] = run_id


def add_duration(result: RunResult) -> None:
    durations: dict[str, float] = st.session_state.setdefault("durations", {})
    durations[result.run_id] = durations.get(result.run_id, 0.0) + result.duration_s


def duration_of(run_id: str | None, session: Session | None = None) -> float | None:
    """Time measured in this browser session, else the time stored with the run."""
    value = st.session_state.get("durations", {}).get(run_id)
    if not value and session is not None and run_id:
        value = (session.store.load_meta(run_id) or {}).get("duration_s")
    return float(value) if value else None


def heading(title: str, level: int = 4) -> None:
    st.markdown(layout.heading_html(title, level), unsafe_allow_html=True)


# --- live part: summary strip, graph, step feed ---------------------------------------


@dataclass
class Page:
    strip: Any
    graph: Any
    feed: Any
    left: Any
    right: Any
    header: Any = None

    @classmethod
    def create(cls) -> Page:
        header, strip, graph = st.empty(), st.empty(), st.empty()
        left, right = st.columns(list(theme.MAIN_SPLIT), gap="medium")
        return cls(strip, graph, left.empty(), left, right, header)


def page_palette() -> theme.Palette:
    """Palette of the theme in .streamlit/config.toml (light), whatever the browser
    prefers."""
    return theme.palette_for(st.get_option("theme.base"))


def draw_strip(slot: Any, values: dict[str, Any], *, phase: str, live: bool,
               run_id: str | None, session: Session,
               states: dict[str, graph_view.NodeState]) -> None:
    """Summary card: run badge, metrics and the agent cards (§6)."""
    # while streaming, the stored time is the one of an earlier part only
    duration = duration_of(run_id, None if live else session)
    info = layout.summary(values, phase=phase, live=live, duration_s=duration)
    cards = team.cards(states, values.get("usage", []))
    with slot.container():
        with card():
            st.badge(info.badge, color=layout.BADGE_COLORS[info.badge])
            st.markdown(layout.top_html(info, team.strip_html(cards, avatar_uris()))
                        + layout.progress_html(layout.progress(states, values)),
                        unsafe_allow_html=True)
            if live:
                st.markdown(layout.hint_html(layout.LIVE_HINT), unsafe_allow_html=True)
        if info.badge == "waiting for approval":
            st.warning("The spec is waiting for your approval: open the Spec tab.", icon="✋")
        else:
            st.empty()  # takes the warning's place, so a stale one is cleared at once


def live_states(controller: flow.RunController, live_run: flow.LiveRun, *, awaiting: bool,
                live: bool) -> dict[str, graph_view.NodeState]:
    """Node states once per redraw; the graph and the agent cards both read them."""
    return graph_view.node_states(controller.topology, live_run.events, live_run.values,
                                  awaiting=awaiting, live=live,
                                  stagnation=controller.stagnation)


def draw_graph(slot: Any, controller: flow.RunController, live_run: flow.LiveRun,
               states: dict[str, graph_view.NodeState]) -> None:
    """Graph card: title and legend chips, then the graph in the page's palette."""
    topo = controller.topology
    counts = graph_view.edge_counts(topo, live_run.events)
    used = graph_view.used_edges(topo, live_run.events)
    with slot.container(), card():
        st.markdown(layout.graph_head_html(), unsafe_allow_html=True)
        st.graphviz_chart(graph_view.to_dot(topo, states, counts, used,
                                            palette=page_palette()))


def draw_feed(slot: Any, controller: flow.RunController, live_run: flow.LiveRun, *,
              live: bool) -> None:
    steps = layout.steps(live_run.events, live_run.values)
    with slot.container(), card():
        heading("Steps", 3)
        for i, step in enumerate(steps):
            last = i == len(steps) - 1
            group = panels.GROUPS.get(step.node, (step.node, step.agent))[0]
            with st.container(horizontal=True, vertical_alignment="top", gap="small"):
                if picture := step_picture(group):  # who did the step; none if unreadable
                    st.image(picture, width=STEP_PICTURE_WIDTH, alt=step.agent)
                # an expander, not st.status: info steps need an icon of their own
                with st.expander(step.label, icon=step.icon, expanded=last and not live):
                    st.text("\n".join(step.details) or step.line)
        if live:
            running = graph_view.running_nodes(live_run.events, live_run.values,
                                               stagnation=controller.stagnation)
            names = ", ".join(graph_view.NODE_LABELS.get(n, n) for n in running)
            st.status(f"{names or 'Working'}...", state="running")


def draw_live(page: Page, controller: flow.RunController, live_run: flow.LiveRun, *,
              phase: str, live: bool) -> None:
    run_id = live_run.values.get("run_id")
    if page.header is not None:
        page.header.markdown(layout.run_header_html(live_run.values, phase=phase),
                             unsafe_allow_html=True)
    states = live_states(controller, live_run, awaiting=phase == "awaiting_approval",
                         live=live)
    draw_strip(page.strip, live_run.values, phase=phase, live=live, run_id=run_id,
               session=controller.session, states=states)
    draw_graph(page.graph, controller, live_run, states)
    draw_feed(page.feed, controller, live_run, live=live)


def stream(page: Page, controller: flow.RunController, live_run: flow.LiveRun,
           action: Callable[[flow.LiveRun], RunResult]) -> None:
    """Run `action(live_run)` while redrawing the live part after every event."""
    live_run.redraw = lambda run: draw_live(page, controller, run, phase="live", live=True)
    draw_live(page, controller, live_run, phase="live", live=True)
    with page.left, st.spinner("Working... (clicking anything stops the stream; "
                               "Continue resumes it)"):
        result = action(live_run)
    add_duration(result)
    st.rerun()  # draw the finished or paused run from the checkpoint


# --- sidebar -------------------------------------------------------------------------


def draw_sidebar(view: flow.RunView | None, default_approval: bool) -> tuple[str, bool] | None:
    """Returns (request, require approval) when a new run was submitted."""
    with st.sidebar:
        st.title("ai-software-dev")
        st.caption("Request → spec → code and tests in parallel → sandbox verification")
        if st.button("New run", width="stretch"):
            set_run_id(None)
            st.rerun()
        with st.form("request"):
            text = st.text_area("Request", placeholder="Write a function that ...", height=120,
                                key=REQUEST_KEY)
            require = st.toggle("Require spec approval", value=default_approval)
            submitted = st.form_submit_button("Run", type="primary", width="stretch")
        if view is not None and view.values:
            st.divider()
            st.caption(f"Run {view.run_id}")
            st.markdown(layout.one_line(str(view.values.get("request", "")), REQUEST_PREVIEW))
        if not submitted:
            return None
        try:
            return flow.clean_request(text), require
        except ValueError as exc:
            st.warning(str(exc))
            return None


# --- workspace tabs ------------------------------------------------------------------


def draw_spec_tab(ctx: Context) -> None:
    view = ctx.view
    if view.phase == "awaiting_approval":
        draw_approval(ctx)
    spec = layout.shown_spec(view.values, view.pending)
    if spec is None:
        st.caption(layout.EMPTY_STATES["Spec"])
        return
    st.markdown(f"**{spec.title}**: {spec.summary}")
    for section in layout.spec_sections(spec):
        heading(section.title)
        if section.kind == "code":
            st.code(section.body, language="python")
        elif section.kind == "table":
            st.dataframe(section.body, hide_index=True, width="content")
        elif section.kind == "bullets":
            st.markdown("\n".join(f"- {item}" for item in section.body))
        else:
            st.text(section.body)


def draw_approval(ctx: Context) -> None:
    view = ctx.view
    assert view.pending is not None
    slot = st.empty()
    with slot.container(), card():
        st.subheader("Spec approval")
        if revision := int(view.pending.get("revision", 0)):
            st.caption(f"Revision {revision}")
        approved = st.button("Approve", type="primary")
        feedback = st.text_area("What should change?", key=f"feedback-{view.run_id}")
        revised = st.button("Revise")
    if not (approved or revised):
        return
    try:
        answer = flow.approve() if approved else flow.revise(feedback)
    except ValueError as exc:
        st.warning(str(exc))
        return
    slot.empty()
    stream(ctx.page, ctx.controller, flow.LiveRun.from_state(view.values),
           lambda live: ctx.controller.answer(view.run_id, answer, live))


def draw_files(ctx: Context, names: tuple[str, ...]) -> None:
    files = layout.workspace_files(ctx.view.values)
    for name in names:
        st.markdown(f"**{name}**")
        if name in files:
            st.code(files[name], language="python")
        else:
            st.caption(layout.EMPTY_STATES[name])


def draw_code_tab(ctx: Context) -> None:
    draw_files(ctx, (SOLUTION_FILE,))


def draw_tests_tab(ctx: Context) -> None:
    draw_files(ctx, (TESTS_FILE, EXAMPLES_FILE))


def draw_verification_tab(ctx: Context) -> None:
    view = panels.run_verification(ctx.view.values)
    if view is None:
        st.caption(layout.EMPTY_STATES["Verification"])
        return
    st.markdown("  ".join(f"{STAGE_ICONS[s.mark]} {s.name}" for s in view.stages)
                + f"  \n{view.label}")
    cols = st.columns(list(theme.METRIC_ROW))
    cols[0].metric("Passed", view.passed)
    cols[1].metric("Failed", view.failed)
    cols[2].metric("Contested", view.contested)
    if view.tests:
        st.dataframe([{"File": t.file, "Test": t.name, "Outcome": t.outcome,
                       "Message": t.message} for t in view.tests],
                     hide_index=True, width="content")
    if view.diagnostics:
        heading(f"Error output ({view.failing_file or 'runner'})")
        st.code(view.diagnostics, language="text")


def draw_result_tab(ctx: Context) -> None:
    result = panels.result_view(ctx.view.values)
    if result is None:
        st.caption(layout.EMPTY_STATES["Result"])
        return
    message = f"{result.status}: {result.label} ({result.reason})"
    if result.passed:
        st.success(message)
    else:
        st.error(message)
    for abort, data in zip(result.aborts, ctx.view.values.get("aborts", []), strict=False):
        st.warning(f"Aborted: {abort}\n\n{layout.abort_hint(data)}")
    duration = duration_of(ctx.view.run_id, ctx.session)
    cols = st.columns(list(theme.RESULT_ROW))
    cols[0].metric("Fix rounds", result.attempts)
    cols[1].metric("Tokens", f"{result.tokens:,}")
    cols[2].metric("LLM calls", result.calls)
    cols[3].metric("Time", layout.format_duration(duration or result.llm_time_s),
                   help=None if duration else "LLM time")
    if result.models:
        st.dataframe([{"Role": role, "Models": ", ".join(models)}
                      for role, models in result.models.items()],
                     hide_index=True, width="content")
    with st.container(horizontal=True):
        zip_path = ctx.session.store.zip_path(ctx.view.run_id)
        if zip_path.is_file():
            st.download_button("Download zip", zip_path.read_bytes(), file_name=zip_path.name,
                               mime="application/zip", type="primary")
        # the whole run in one Markdown file, from what the run stored (no model call)
        meta = ctx.session.store.load_meta(ctx.view.run_id) or {}
        text = report.run_report_md(ctx.view.values,
                                    diffs.rounds(ctx.session.snapshots(ctx.view.run_id)),
                                    created=meta.get("created"), duration_s=duration)
        st.download_button("Download report", text.encode("utf-8"),
                           file_name=report.report_filename(ctx.view.run_id),
                           mime="text/markdown", icon=":material/description:")


def draw_diff_tab(ctx: Context) -> None:
    found = diffs.rounds(ctx.session.snapshots(ctx.view.run_id))
    if not found:
        st.caption(layout.EMPTY_STATES["Diff"])
        return
    index = st.selectbox("Round", range(len(found)), index=len(found) - 1,
                         format_func=lambda i: found[i].title,
                         key=f"diff-round-{ctx.view.run_id}")
    chosen = found[index]
    if not chosen.changes:
        st.caption("No file changed in this round.")
    for change in chosen.changes:
        st.markdown(f"**{change.header}**")
        st.code(change.diff, language="diff")


def draw_prompts_tab(ctx: Context) -> None:
    calls = prompts.call_views(ctx.session.store.load_llm_calls(ctx.view.run_id))
    if not calls:
        st.caption(prompts.NO_LOG)
        return
    for call in calls:
        icon = ":material/cancel:" if call.failed else ":material/check_circle:"
        with st.expander(call.title, icon=icon):
            st.caption("  \n".join(call.meta))
            for message in call.messages:
                st.markdown(f"**{message.role.title()}**")
                st.code(message.content, language="markdown", wrap_lines=True)
            if call.error:
                st.error(call.error)
            if call.response:
                st.markdown("**Response**")
                st.code(call.response, language="json", wrap_lines=True)
            if call.problems:
                st.warning(f"Rejected, sent back for repair:\n\n{call.problems}")
            elif call.parsed and not call.response.strip():
                st.markdown("**Parsed output**")
                st.code(call.parsed, language="json", wrap_lines=True)


@dataclass
class Context:
    session: Session
    controller: flow.RunController
    view: flow.RunView
    page: Page


TAB_DRAWERS: dict[str, Callable[[Context], None]] = {
    "Spec": draw_spec_tab,
    "Code": draw_code_tab,
    "Tests": draw_tests_tab,
    "Verification": draw_verification_tab,
    "Diff": draw_diff_tab,
    "Prompts": draw_prompts_tab,
    "Result": draw_result_tab,
}


def draw_workspace(ctx: Context) -> None:
    with ctx.page.right, card():
        for tab, name in zip(st.tabs(list(layout.TABS)), layout.TABS, strict=True):
            with tab:
                TAB_DRAWERS[name](ctx)


# --- welcome (no run open) ---------------------------------------------------------


def use_example(text: str) -> None:
    """Button callback: runs before the page, so the request box shows the text at once."""
    st.session_state[REQUEST_KEY] = text


def draw_welcome(page: Page) -> None:
    """First screen: one centered card with the logo, the team and example requests."""
    with page.strip.container(), st.container(border=True, key="dt_card_welcome"):
        st.markdown(layout.welcome_head_html(logo_uri(page_palette().logo)),
                    unsafe_allow_html=True)
        with st.container(key="dt_welcome_note"):
            st.info(layout.WELCOME_NOTE)
        st.markdown(layout.welcome_team_html(avatar_uris()), unsafe_allow_html=True)
        with st.container(horizontal=True, horizontal_alignment="center", key="dt_examples"):
            for i, (label, request) in enumerate(layout.EXAMPLES):
                st.button(label, key=f"ui_example_{i}", on_click=use_example,
                          args=(request,), help=request)


# --- page ----------------------------------------------------------------------------


def main() -> None:
    settings = load_settings(config_path())
    try:
        session = get_session(config_path())
    except SandboxUnavailable as exc:  # Docker Desktop not running, image missing or old
        st.error(str(exc))
        st.stop()
    controller = flow.RunController(session)
    run_id = current_run_id()
    view = controller.view(run_id) if run_id else None

    submitted = draw_sidebar(view, settings.workflow.require_spec_approval)
    page = Page.create()

    if submitted is not None:
        request, require = submitted
        new_id = flow.new_run_id()
        set_run_id(new_id)
        stream(page, controller, flow.LiveRun({"request": request, "run_id": new_id}),
               lambda live: controller.start(new_id, request, require_approval=require,
                                             live=live))
        return
    if view is None:
        draw_welcome(page)
        return
    if view.phase == "idle":
        page.right.warning(f"No run {view.run_id!r} in the checkpoints. Start a new run.")
        return

    draw_live(page, controller, flow.LiveRun.from_state(view.values), phase=view.phase,
              live=False)
    if view.phase == "interrupted":
        with page.left:
            st.info("This run stopped before it finished.")
            if st.button("Continue", type="primary"):
                stream(page, controller, flow.LiveRun.from_state(view.values),
                       lambda live: controller.resume(view.run_id, live))
    draw_workspace(Context(session, controller, view, page))


main()
