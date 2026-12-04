"""Graph wiring (design §7)."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from devteam.nodes.analysis import make_analyst_node, make_spec_review_node
from devteam.nodes.finalize import make_finalize_node
from devteam.nodes.production import (
    make_developer_fix_node,
    make_developer_write_node,
    make_example_tests_node,
    make_qa_fix_node,
    make_qa_write_node,
)
from devteam.nodes.verification import make_verify_node
from devteam.ports import Deps
from devteam.routing import Route, evaluate
from devteam.settings import Settings
from devteam.state import DevState, Mode

FAN_OUT = ["developer_write", "qa_write", "make_example_tests"]
# F-see (§15.2): QA reads the Developer's code, so it runs after developer_write.
FAN_OUT_QA_SEES_CODE = ["developer_write", "make_example_tests"]
JOIN_QA_SEES_CODE = ["qa_write", "make_example_tests"]

DevGraph = CompiledStateGraph[DevState, None, DevState, DevState]


def route_after_analyst(state: DevState) -> str:
    return "finalize" if state.get("aborts") else "spec_review"


def route_after_review(state: DevState) -> str | list[str]:
    # The revision limit is enforced in the spec_review node; here we only read the result.
    if state.get("spec_feedback"):
        return "analyst"
    return FAN_OUT  # parallel fan-out


def route_after_developer_fix(state: DevState) -> str:
    if state.get("aborts"):
        return "finalize"
    return "qa_fix" if state.get("disputes") else "verify"


def route_after_qa_fix(state: DevState) -> str:
    return "finalize" if state.get("aborts") else "verify"


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver[str] | None = None) -> DevGraph:
    stagnation = deps.settings.workflow.stagnation_detection
    sees_code = deps.settings.workflow.qa_sees_code

    def route_to_production(state: DevState) -> str | list[str]:
        route = route_after_review(state)
        return FAN_OUT_QA_SEES_CODE if sees_code and isinstance(route, list) else route

    def route_after_verify(state: DevState) -> Route:
        if state.get("aborts"):  # an agent aborted the run (budget, models, output)
            return "finalize"
        return evaluate(state, stagnation_detection=stagnation).route

    builder = StateGraph(DevState)
    builder.add_node("analyst", make_analyst_node(deps))
    builder.add_node("spec_review", make_spec_review_node(deps))
    builder.add_node("developer_write", make_developer_write_node(deps))
    builder.add_node("qa_write", make_qa_write_node(deps))
    builder.add_node("make_example_tests", make_example_tests_node(deps))
    builder.add_node("verify", make_verify_node(deps))
    builder.add_node("developer_fix", make_developer_fix_node(deps))
    builder.add_node("qa_fix", make_qa_fix_node(deps))
    builder.add_node("finalize", make_finalize_node(deps))

    builder.add_edge(START, "analyst")
    builder.add_conditional_edges("analyst", route_after_analyst, ["spec_review", "finalize"])
    builder.add_conditional_edges("spec_review", route_to_production, ["analyst", *FAN_OUT])
    if sees_code:
        # F-see: QA after the Developer; verify waits for QA and the example tests
        builder.add_edge("developer_write", "qa_write")
        builder.add_edge(JOIN_QA_SEES_CODE, "verify")
    else:
        # join: verify does not start until all three have finished
        builder.add_edge(FAN_OUT, "verify")
    builder.add_conditional_edges("verify", route_after_verify,
                                  ["finalize", "developer_fix", "qa_fix"])
    builder.add_conditional_edges("developer_fix", route_after_developer_fix,
                                  ["qa_fix", "verify", "finalize"])
    builder.add_conditional_edges("qa_fix", route_after_qa_fix, ["verify", "finalize"])
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer or InMemorySaver())


def sqlite_checkpointer(path: str | Path = "runs/checkpoints.sqlite") -> SqliteSaver:
    """Persistent checkpointer.

    `SqliteSaver.from_conn_string(...)` is a context manager, so it cannot be
    passed to `compile()` directly; we open the connection ourselves.
    `check_same_thread=False` lets the CLI and Streamlit share the connection.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(str(p), check_same_thread=False))


def initial_state(
    request: str,
    *,
    settings: Settings,
    mode: Mode = "interactive",
    run_id: str | None = None,
    forced_signature: str | None = None,
) -> DevState:
    return DevState(
        request=request,
        run_id=run_id or uuid.uuid4().hex[:12],
        mode=mode,
        forced_signature=forced_signature,
        spec_revisions=0,
        attempt=0,
        max_attempts=settings.workflow.max_attempts,
        dispute_counts={},
        contested_tests=[],
        disputes=[],
        history=[],
        best=None,
        report=None,
        status="running",
        events=[],
        usage=[],
        aborts=[],
    )


def run_config(run_id: str, settings: Settings) -> RunnableConfig:
    return {
        "configurable": {"thread_id": run_id},
        "recursion_limit": settings.workflow.recursion_limit,
    }
