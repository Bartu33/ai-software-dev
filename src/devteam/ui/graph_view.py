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
from typing import Any, Final, Literal, cast, get_args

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
from devteam.ui import theme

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

# fill, font color of the main theme. The values live in `theme`.
NODE_COLORS: Final[dict[NodeState, tuple[str, str]]] = {
    state: theme.STATE_COLORS[state] for state in get_args(NodeState)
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
def edge_styles(palette: theme.Palette = theme.DEFAULT) -> dict[str, str]:
    p = palette
    return {
        "main": f'color="{p.edge_main}", penwidth=1.6',
        "loop": f'style=dashed, color="{p.edge_loop}", penwidth=1.0',
        "loop_used": f'style=dashed, color="{p.edge_loop_used}", penwidth=1.4',
        "exit": f'style=dashed, color="{p.edge_exit}", penwidth=0.6, arrowsize=0.4, '
                "constraint=false",
        "exit_used": f'style=dashed, color="{p.edge_loop}", penwidth=1.0, constraint=false',
    }


EDGE_STYLES: Final[dict[str, str]] = edge_styles()
LABEL_BG: Final = theme.DEFAULT.label_bg  # the page background, so lines do not cross it


def _loop_label(word: str, count: int, palette: theme.Palette = theme.DEFAULT) -> str:
    # An HTML label with a background box stays readable where the back edges cross.
    return (f'label=<<table border="0" cellborder="0" cellpadding="2" '
            f'bgcolor="{palette.label_bg}">'
            f'<tr><td><font color="{palette.label_text}" point-size="10">{word} '
            f"{TIMES}{count}</font></td></tr></table>>")


def _edge_attrs(edge: Edge, counts: Mapping[tuple[str, str], int],
                used: frozenset[tuple[str, str]],
                palette: theme.Palette = theme.DEFAULT) -> str:
    key = (edge.source, edge.target)
    kind = edge_kind(edge)
    styles = edge_styles(palette)
    if kind == "main":
        return styles["main"]
    if kind == "exit":  # never labelled
        return styles["exit_used" if key in used else "exit"]
    if count := counts.get(key, 0):
        return f'{styles["loop_used"]}, {_loop_label(LOOP_LABELS[key], count, palette)}'
    return styles["loop_used" if key in used else "loop"]


def _outline(color: theme.StateColor) -> str:
    """Node outline of a palette with borders; nothing for one without (dark)."""
    return f', color="{color.border}", penwidth=1.2' if color.border else ""


def to_dot(topo: Topology, states: Mapping[str, NodeState],
           counts: Mapping[tuple[str, str], int],
           used: frozenset[tuple[str, str]] = frozenset(),
           *, palette: theme.Palette | None = None) -> str:
    """`counts` from `edge_counts`, `used` from `used_edges`; `palette` is the page's
    theme (the main one when left out)."""
    pal = palette or theme.DEFAULT
    lines = [
        "digraph run {",
        '  graph [rankdir=LR, bgcolor="transparent", nodesep=0.25, ranksep=0.35, '
        'pad=0.05, size="11,2.6"];',
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, '
        'height=0.3, margin="0.12,0.04", penwidth=0];',
        '  edge [fontname="Helvetica", fontsize=10, arrowsize=0.6];',
    ]
    for node in topo.nodes:
        color = pal.states[states.get(node, "pending")]
        if node in (START, END):
            lines.append(f'  {_quote(node)} [shape=circle, label="", width=0.14, '
                         f'fillcolor="{color.fill}"{_outline(color)}];')
        else:
            label = NODE_LABELS.get(node, node)
            lines.append(f'  {_quote(node)} [label={_quote(label)}, fillcolor="{color.fill}", '
                         f'fontcolor="{color.text}"{_outline(color)}];')
    for edge in topo.edges:
        attrs = _edge_attrs(edge, counts, used, pal)
        lines.append(f"  {_quote(edge.source)} -> {_quote(edge.target)} [{attrs}];")
    lines.append("}")
    return "\n".join(lines)
