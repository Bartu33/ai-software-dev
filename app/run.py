"""Run page of the Streamlit app (design §10.2); `app/main.py` is the entry point.

The page only draws: runs are driven by `devteam.session.Session`, the flow and the panel
contents come from `devteam.ui`. `DEVTEAM_CONFIG` selects another config.yaml.

Layout: summary strip and live graph on top, then the step feed (left) and the workspace
tabs (right). The sidebar starts runs. `?run=<run_id>` opens a run (the History page
links here that way).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import streamlit as st

from devteam import cli
from devteam.execution.sandbox import SandboxUnavailable
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.session import RunResult, Session
from devteam.settings import load_settings
from devteam.ui import diffs, flow, graph_view, layout, panels, prompts

STAGE_ICONS = {"passed": "✓", "failed": "✗", "not_run": "·"}
REQUEST_PREVIEW = 120


@st.cache_resource
def get_session(config: str) -> Session:
    # cli.make_session builds the real agents; the tests swap cli.make_deps for fakes
    return cli.make_session(load_settings(config))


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


# --- live part: summary strip, graph, step feed ---------------------------------------


@dataclass
class Page:
    strip: Any
    graph: Any
    feed: Any
    left: Any
    right: Any

    @classmethod
    def create(cls) -> Page:
        strip, graph = st.empty(), st.empty()
        left, right = st.columns([1, 2], gap="medium")
        return cls(strip, graph, left.empty(), left, right)


def draw_strip(slot: Any, values: dict[str, Any], *, phase: str, live: bool,
               run_id: str | None, session: Session) -> None:
    # while streaming, the stored time is the one of an earlier part only
    duration = duration_of(run_id, None if live else session)
    info = layout.summary(values, phase=phase, live=live, duration_s=duration)
    with slot.container():
        st.badge(info.badge, color=layout.BADGE_COLORS[info.badge])
        st.markdown(layout.strip_html(info), unsafe_allow_html=True)
        if info.badge == "waiting for approval":
            st.warning("The spec is waiting for your approval: open the Spec tab.", icon="✋")


def draw_graph(slot: Any, controller: flow.RunController, live_run: flow.LiveRun, *,
               awaiting: bool, live: bool) -> None:
    topo = controller.topology
    states = graph_view.node_states(topo, live_run.events, live_run.values, awaiting=awaiting,
                                    live=live, stagnation=controller.stagnation)
    counts = graph_view.edge_counts(topo, live_run.events)
    used = graph_view.used_edges(topo, live_run.events)
    slot.graphviz_chart(graph_view.to_dot(topo, states, counts, used))


def draw_feed(slot: Any, controller: flow.RunController, live_run: flow.LiveRun, *,
              live: bool) -> None:
    steps = layout.steps(live_run.events, live_run.values)
    with slot.container():
        st.markdown("**Steps**")
        for i, step in enumerate(steps):
            last = i == len(steps) - 1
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
    draw_strip(page.strip, live_run.values, phase=phase, live=live, run_id=run_id,
               session=controller.session)
    draw_graph(page.graph, controller, live_run, awaiting=phase == "awaiting_approval",
               live=live)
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
            text = st.text_area("Request", placeholder="Write a function that ...", height=120)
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
        st.caption("No spec yet.")
        return
    st.markdown(f"**{spec.title}**: {spec.summary}")
    for section in layout.spec_sections(spec):
        st.markdown(f"**{section.title}**")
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
    with slot.container(border=True):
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
            st.caption("Not written yet.")


def draw_code_tab(ctx: Context) -> None:
    draw_files(ctx, (SOLUTION_FILE,))


def draw_tests_tab(ctx: Context) -> None:
    draw_files(ctx, (TESTS_FILE, EXAMPLES_FILE))


def draw_verification_tab(ctx: Context) -> None:
    view = panels.run_verification(ctx.view.values)
    if view is None:
        st.caption("Nothing was verified yet.")
        return
    st.markdown("  ".join(f"{STAGE_ICONS[s.mark]} {s.name}" for s in view.stages)
                + f"  \n{view.label}")
    cols = st.columns([1, 1, 1, 3])
    cols[0].metric("Passed", view.passed)
    cols[1].metric("Failed", view.failed)
    cols[2].metric("Contested", view.contested)
    if view.tests:
        st.dataframe([{"File": t.file, "Test": t.name, "Outcome": t.outcome,
                       "Message": t.message} for t in view.tests],
                     hide_index=True, width="content")
    if view.diagnostics:
        st.markdown(f"**Error output** ({view.failing_file or 'runner'})")
        st.code(view.diagnostics, language="text")


def draw_result_tab(ctx: Context) -> None:
    result = panels.result_view(ctx.view.values)
    if result is None:
        st.caption("The run has not finished yet.")
        return
    message = f"{result.status}: {result.label} ({result.reason})"
    if result.passed:
        st.success(message)
    else:
        st.error(message)
    for abort in result.aborts:
        st.warning(f"Aborted: {abort}")
    duration = duration_of(ctx.view.run_id, ctx.session)
    cols = st.columns([1, 1, 1, 1, 2])
    cols[0].metric("Fix rounds", result.attempts)
    cols[1].metric("Tokens", f"{result.tokens:,}")
    cols[2].metric("LLM calls", result.calls)
    cols[3].metric("Time", layout.format_duration(duration or result.llm_time_s),
                   help=None if duration else "LLM time")
    if result.models:
        st.dataframe([{"Role": role, "Models": ", ".join(models)}
                      for role, models in result.models.items()],
                     hide_index=True, width="content")
    zip_path = ctx.session.store.zip_path(ctx.view.run_id)
    if zip_path.is_file():
        st.download_button("Download zip", zip_path.read_bytes(), file_name=zip_path.name,
                           mime="application/zip", type="primary")


def draw_diff_tab(ctx: Context) -> None:
    found = diffs.rounds(ctx.session.snapshots(ctx.view.run_id))
    if not found:
        st.caption(diffs.NO_ROUNDS)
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
    with ctx.page.right:
        for tab, name in zip(st.tabs(list(layout.TABS)), layout.TABS, strict=True):
            with tab:
                TAB_DRAWERS[name](ctx)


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
        page.right.info("Write a request in the sidebar and press Run.")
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
