"""Graph nodes: connect the agents and execution to the state (design §12)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Protocol

from devteam.agents.base import AgentOutputError
from devteam.events import event
from devteam.llm.factory import AllModelsFailed
from devteam.llm.runs import RunScope, run_scope
from devteam.llm.usage import BudgetExceeded
from devteam.state import Abort

if TYPE_CHECKING:
    from devteam.state import DevState

NodeUpdate = dict[str, Any]

# Errors that end the run as "aborted" instead of crashing the graph (§9.6, §9.8).
AbortError = BudgetExceeded | AllModelsFailed | AgentOutputError
ABORT_ERRORS = (BudgetExceeded, AllModelsFailed, AgentOutputError)


class Node(Protocol):
    """LangGraph node signature: takes the state, returns the fields to update."""

    def __call__(self, state: DevState) -> NodeUpdate: ...


@contextmanager
def agent_scope(state: DevState) -> Iterator[RunScope]:
    """Agent calls inside the block share the run's budget and families (`llm/runs.py`)."""
    with run_scope(state["run_id"], state.get("usage", []), state.get("attempt", 0)) as scope:
        yield scope


def abort_reason(exc: AbortError) -> str:
    if isinstance(exc, BudgetExceeded):
        return "budget_exceeded"
    if isinstance(exc, AllModelsFailed):
        return "all_models_failed"
    return "invalid_agent_output"


def aborted(node: str, exc: AbortError) -> NodeUpdate:
    """State update of a node whose agent call ended the run."""
    abort = Abort(node=node, reason=abort_reason(exc), message=str(exc))
    if isinstance(exc, AllModelsFailed):
        abort["transient"] = exc.transient
    return {
        "aborts": [abort],
        "events": [event(node, "error", f"Run aborted: {exc}", {"reason": abort["reason"]})],
        "usage": list(exc.usage),
    }
