"""Graph nodes: connect the agents and execution to the state (design §12)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from devteam.state import DevState

NodeUpdate = dict[str, Any]


class Node(Protocol):
    """LangGraph node signature: takes the state, returns the fields to update."""

    def __call__(self, state: DevState) -> NodeUpdate: ...
