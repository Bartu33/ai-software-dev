"""Live graph view of a run (design §10.2): node states, fix-round counters, DOT text.

The nodes and edges are read from the compiled graph, so the picture follows
`devteam.graph`. Nodes only write events when they finish; which node is running now is
worked out here from the last finished node and the state, with the graph's own routers.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Final, Literal, cast

from langchain_core.runnables.graph import Graph

from devteam.graph import (
    FAN_OUT,
    route_after_analyst,
    route_after_developer_fix,
    route_after_qa_fix,
    route_after_review,
)
from devteam.routing import evaluate
from devteam.state import DevState, Event

NodeState = Literal["pending", "running", "done", "error", "awaiting"]

START: Final = "__start__"
END: Final = "__end__"

NODE_LABELS: Final[dict[str, str]] = {
    "analyst": "Analyst",
    "spec_review": "Spec review",
    "developer_write": "Developer",
    "qa_write": "QA",
    "make_example_tests": "Example tests",
    "verify": "Verify",
    "developer_fix": "Developer fix",
    "qa_fix": "QA fix",
    "finalize": "Finalize",
}

# fill, font color; readable on the dark theme
NODE_COLORS: Final[dict[NodeState, tuple[str, str]]] = {
    "pending": ("#3a3f4b", "#c9ccd3"),
    "running": ("#2f6fde", "#ffffff"),
    "done": ("#1f8a4c", "#ffffff"),
    "error": ("#c0392b", "#ffffff"),
    "awaiting": ("#e0b100", "#1b1b1b"),
}

# Edges the router takes back into the loop, with the word their counter uses.
LOOP_LABELS: Final[dict[tuple[str, str], str]] = {
    ("spec_review", "analyst"): "revise",
    ("verify", "developer_fix"): "fix",
    ("verify", "qa_fix"): "fix",
    ("developer_fix", "qa_fix"): "dispute",
}
TIMES: Final = "\N{MULTIPLICATION SIGN}"  # as in "fix x2"


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    conditional: bool


@dataclass(frozen=True)
class Topology:
    nodes: tuple[str, ...]
    edges: tuple[Edge, ...]

    def has_edge(self, source: str, target: str) -> bool:
        return any(e.source == source and e.target == target for e in self.edges)


def topology(drawable: Graph) -> Topology:
    """Nodes and edges of `compiled_graph.get_graph()`."""
    return Topology(
        nodes=tuple(drawable.nodes),
        edges=tuple(Edge(e.source, e.target, bool(e.conditional)) for e in drawable.edges),
    )


# --- which node runs now -------------------------------------------------------------


def _as_list(route: str | list[str]) -> list[str]:
    return [route] if isinstance(route, str) else list(route)


def _state(values: Mapping[str, Any]) -> DevState:
    return cast(DevState, values)  # the routers only read it


def _after_verify(values: Mapping[str, Any], stagnation: bool) -> list[str]:
    if values.get("aborts") or not values.get("report") or not values.get("spec"):
        return ["finalize"]
    return [evaluate(values, stagnation_detection=stagnation).route]


def running_nodes(events: Sequence[Event | Mapping[str, Any]], values: Mapping[str, Any],
                  *, stagnation: bool = True) -> list[str]:
    """Nodes working while the run streams: the routers applied to the last finished node."""
    if not events:
        return ["analyst"]
    nodes = [str(e["node"]) for e in events]
    last = nodes[-1]
    state = _state(values)
    if last in FAN_OUT:
        # the three run in parallel; verify starts once all of them are done (the join)
        start = max((i for i, n in enumerate(nodes) if n == "spec_review"), default=-1)
        finished = set(nodes[start + 1:])
        return [n for n in FAN_OUT if n not in finished] or ["verify"]
    if last == "analyst":
        return _as_list(route_after_analyst(state))
    if last == "spec_review":
        return _as_list(route_after_review(state))
    if last == "verify":
        return _after_verify(values, stagnation)
    if last == "developer_fix":
        return _as_list(route_after_developer_fix(state))
    if last == "qa_fix":
        return _as_list(route_after_qa_fix(state))
    return []  # finalize, or a node this view does not know


def node_states(topo: Topology, events: Sequence[Event | Mapping[str, Any]],
                values: Mapping[str, Any], *, awaiting: bool = False, live: bool = False,
                stagnation: bool = True) -> dict[str, NodeState]:
    states: dict[str, NodeState] = {n: "pending" for n in topo.nodes}
    for ev in events:
        node = str(ev["node"])
        if node not in states:
            continue
        states[node] = "error" if ev["kind"] == "error" or states[node] == "error" else "done"
    if START in states:
        states[START] = "done"
    if END in states and states.get("finalize") == "done":
        states[END] = "done"
    if awaiting and "spec_review" in states:
        states["spec_review"] = "awaiting"
    if live:
        for node in running_nodes(events, values, stagnation=stagnation):
            if node in states and states[node] != "error":
                states[node] = "running"
    return states


# --- fix rounds ----------------------------------------------------------------------


def _node_runs(events: Sequence[Event | Mapping[str, Any]]) -> list[str]:
    """Node of each step, with the events of one step merged."""
    runs: list[str] = []
    for ev in events:
        node = str(ev["node"])
        if not runs or runs[-1] != node:
            runs.append(node)
    return runs


def edge_counts(topo: Topology, events: Sequence[Event | Mapping[str, Any]],
                ) -> Counter[tuple[str, str]]:
    """How often each loop edge was taken.

    The loop nodes run alone (never next to a parallel branch), so the step before a fix
    node is the one the router came from.
    """
    counts: Counter[tuple[str, str]] = Counter()
    for source, target in pairwise(_node_runs(events)):
        if (source, target) in LOOP_LABELS and topo.has_edge(source, target):
            counts[(source, target)] += 1
    return counts


def used_edges(topo: Topology, events: Sequence[Event | Mapping[str, Any]],
               ) -> frozenset[tuple[str, str]]:
    """Edges between consecutive steps; enough to tell which early exit a run took."""
    return frozenset(pair for pair in pairwise(_node_runs(events)) if topo.has_edge(*pair))


EdgeKind = Literal["main", "loop", "exit"]


def edge_kind(edge: Edge) -> EdgeKind:
    """`main`: the happy path; `loop`: fix, dispute and revise rounds; `exit`: an early
    stop (abort) that goes straight to finalize."""
    if edge.target == "finalize" and edge.source != "verify":
        return "exit"
    if (edge.source, edge.target) in LOOP_LABELS or edge.source in ("developer_fix", "qa_fix"):
        return "loop"
    return "main"


# --- DOT -----------------------------------------------------------------------------


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# Edge looks by kind: the happy path stands out, unused early exits stay in the
# background and get the normal loop look once a run took them.
EDGE_STYLES: Final[dict[str, str]] = {
    "main": 'color="#b9bdc8", penwidth=1.6',
    "loop": 'style=dashed, color="#7a8091", penwidth=1.0',
    "loop_used": 'style=dashed, color="#d6d8de", penwidth=1.4',
    "exit": 'style=dashed, color="#454a56", penwidth=0.6, arrowsize=0.4, constraint=false',
    "exit_used": 'style=dashed, color="#7a8091", penwidth=1.0, constraint=false',
}
LABEL_BG: Final = "#1e2129"  # the theme's secondary background, so lines do not cross it


def _loop_label(word: str, count: int) -> str:
    # An HTML label with a background box stays readable where the back edges cross.
    return (f'label=<<table border="0" cellborder="0" cellpadding="2" bgcolor="{LABEL_BG}">'
            f'<tr><td><font color="#ffffff" point-size="10">{word} {TIMES}{count}</font>'
            "</td></tr></table>>")


def _edge_attrs(edge: Edge, counts: Mapping[tuple[str, str], int],
                used: frozenset[tuple[str, str]]) -> str:
    key = (edge.source, edge.target)
    kind = edge_kind(edge)
    if kind == "main":
        return EDGE_STYLES["main"]
    if kind == "exit":  # never labelled
        return EDGE_STYLES["exit_used" if key in used else "exit"]
    if count := counts.get(key, 0):
        return f'{EDGE_STYLES["loop_used"]}, {_loop_label(LOOP_LABELS[key], count)}'
    return EDGE_STYLES["loop_used" if key in used else "loop"]


def to_dot(topo: Topology, states: Mapping[str, NodeState],
           counts: Mapping[tuple[str, str], int],
           used: frozenset[tuple[str, str]] = frozenset()) -> str:
    """`counts` from `edge_counts`, `used` from `used_edges`."""
    lines = [
        "digraph run {",
        '  graph [rankdir=LR, bgcolor="transparent", nodesep=0.25, ranksep=0.35, '
        'pad=0.05, size="11,2.6"];',
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, '
        'height=0.3, margin="0.12,0.04", penwidth=0];',
        '  edge [fontname="Helvetica", fontsize=10, arrowsize=0.6];',
    ]
    for node in topo.nodes:
        fill, font = NODE_COLORS[states.get(node, "pending")]
        if node in (START, END):
            lines.append(f'  {_quote(node)} [shape=circle, label="", width=0.14, '
                         f'fillcolor="{fill}"];')
        else:
            label = NODE_LABELS.get(node, node)
            lines.append(f'  {_quote(node)} [label={_quote(label)}, fillcolor="{fill}", '
                         f'fontcolor="{font}"];')
    for edge in topo.edges:
        attrs = _edge_attrs(edge, counts, used)
        lines.append(f"  {_quote(edge.source)} -> {_quote(edge.target)} [{attrs}];")
    lines.append("}")
    return "\n".join(lines)
