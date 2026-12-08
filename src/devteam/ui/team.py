"""Team strip (UI_DESIGN.md §6): one card per LLM agent with its avatar, state and model.

The state of a card is read from `graph_view.node_states()`, grouped by role; nothing is
worked out a second time, so the graph and the cards cannot disagree (§12.6). Plain data
in, HTML out: the page only loads the avatar files and draws the result.
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, get_args

from devteam.store import models_by_role
from devteam.ui import theme
from devteam.ui.layout import ARROW, ROLE_NAMES, short_model

AgentState = Literal["pending", "running", "done", "error", "awaiting"]

# The LLM agents, in the order of the flow; a new agent is one more entry here and in
# ROLE_NODES (the cards wrap on their own). Router, Verify and Finalize have no card.
ROLE_ORDER: Final = ("analyst", "developer", "qa")
ROLE_NODES: Final[dict[str, tuple[str, ...]]] = {
    "analyst": ("analyst", "spec_review"),
    "developer": ("developer_write", "developer_fix"),
    "qa": ("qa_write", "qa_fix"),
}

# State -> what the card says. Never color alone (§5.15): an icon and a word as well.
STATUS_TEXT: Final[dict[AgentState, str]] = {
    "pending": "Waiting",
    "running": "Working…",
    "done": "Done",
    "error": "Error",
    "awaiting": "Awaiting approval",
}
STATUS_ICON: Final[dict[AgentState, str]] = {
    state: theme.STATE_ICONS[state] for state in get_args(AgentState)
}
# One line under the name: what the agent does in the flow.
ROLE_JOBS: Final[dict[str, str]] = {
    "analyst": "Writes the spec",
    "developer": "Writes solution.py",
    "qa": "Tests from the spec only",
}
NO_MODEL: Final = "—"

# A card takes the most telling state of its nodes.
_PRIORITY: Final[tuple[AgentState, ...]] = ("running", "awaiting", "error", "done")


def role_states(node_states: Mapping[str, str]) -> dict[str, AgentState]:
    """Card state per role from the graph's node states; unknown nodes are ignored."""
    result: dict[str, AgentState] = {}
    for role in ROLE_ORDER:
        states = {node_states.get(node) for node in ROLE_NODES[role]}
        result[role] = next((s for s in _PRIORITY if s in states), "pending")
    return result


@dataclass(frozen=True)
class AgentCard:
    role: str  # "developer"
    name: str  # "Developer"
    job: str  # "Writes solution.py"
    state: AgentState
    models: str  # short names, "a → b" after a fallback; NO_MODEL before the first call
    full: str  # provider-qualified names, for the tooltip

    @property
    def status(self) -> str:
        return f"{STATUS_ICON[self.state]} {STATUS_TEXT[self.state]}"


def cards(node_states: Mapping[str, str], usage: Sequence[Any]) -> list[AgentCard]:
    states = role_states(node_states)
    models = models_by_role(usage)
    result = []
    for role in ROLE_ORDER:
        used = models.get(role, [])
        result.append(AgentCard(
            role=role,
            name=ROLE_NAMES.get(role, role.title()),
            job=ROLE_JOBS.get(role, ""),
            state=states[role],
            models=f" {ARROW} ".join(short_model(m) for m in used) or NO_MODEL,
            full=f" {ARROW} ".join(used),
        ))
    return result


def _avatar(card: AgentCard, avatars: Mapping[str, str]) -> str:
    """The picture as a data URI, or the role's initial when the file is missing (§6.4)."""
    name = html.escape(card.name)
    if src := avatars.get(card.role):
        return f'<img src="{html.escape(src)}" alt="{name}" width="56" height="56">'
    return f'<span class="dt-avatar-initial" aria-hidden="true">{name[:1]}</span>'


def card_html(card: AgentCard, avatars: Mapping[str, str]) -> str:
    title = f' title="{html.escape(card.full)}"' if card.full else ""
    return (
        f'<div class="dt-agent dt-agent--{card.state}" role="listitem" '
        f'aria-label="{html.escape(card.name)}: {html.escape(STATUS_TEXT[card.state])}">'
        f'<div class="dt-avatar">{_avatar(card, avatars)}</div>'
        f'<div class="dt-agent-body">'
        f'<div class="dt-agent-name">{html.escape(card.name)}</div>'
        f'<div class="dt-agent-job">{html.escape(card.job)}</div>'
        f'<div class="dt-agent-status">{html.escape(card.status)}</div>'
        f'<div class="dt-models"{title}>{html.escape(card.models)}</div>'
        f"</div></div>"
    )


def strip_html(agent_cards: Sequence[AgentCard], avatars: Mapping[str, str]) -> str:
    """The cards in a wrapping row; `avatars` maps a role to a data URI."""
    body = "".join(card_html(card, avatars) for card in agent_cards)
    return f'<div class="dt-team" role="list" aria-label="Agent team">{body}</div>'
