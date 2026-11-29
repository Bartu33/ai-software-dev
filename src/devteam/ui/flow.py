"""Run flow of the Streamlit page (design §10.2): start, pause at spec approval, resume.

Synchronous model, no thread or queue: the run streams inside the page script. At spec
approval `ask_spec` returns None, so `Session` pauses the run and the page keeps only the
run id. A click on Approve or Revise reruns the script, which resumes the run with that
answer through `Session.resume`. Everything else is read back from the checkpoint, so a
reloaded page draws the same run.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from devteam.session import AskSpec, RunResult, Session, SpecAnswer
from devteam.state import Event, Mode
from devteam.ui.graph_view import Topology, topology
from devteam.ui.panels import TERMINAL

Phase = Literal["idle", "awaiting_approval", "interrupted", "finished"]

# State fields merged with a reducer in the graph (§6); every other field is replaced.
_APPENDED = ("usage", "aborts")


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


def clean_request(text: str) -> str:
    request = " ".join(text.split())
    if not request:
        raise ValueError("Type a request first.")
    return request


def approve() -> dict[str, Any]:
    return {"approved": True}


def revise(feedback: str) -> dict[str, Any]:
    text = feedback.strip()
    if not text:
        raise ValueError("Write what should change in the spec.")
    return {"approved": False, "feedback": text}


def pause(payload: dict[str, Any]) -> SpecAnswer:
    """`ask_spec` of the page: never waits, the run pauses until the user clicks."""
    return None


def answer_once(answer: dict[str, Any]) -> AskSpec:
    """Give the clicked answer to the waiting interrupt; pause at any later one.

    After a revision the Analyst writes a new spec and the run stops at approval again;
    that question belongs to the next click.
    """
    pending: list[dict[str, Any]] = [answer]

    def ask(payload: dict[str, Any]) -> SpecAnswer:
        return pending.pop() if pending else None

    return ask


def phase(values: Mapping[str, Any], pending: Mapping[str, Any] | None) -> Phase:
    if not values:
        return "idle"
    if pending is not None:
        return "awaiting_approval"
    if values.get("final") is not None and values.get("status") in TERMINAL:
        return "finished"
    return "interrupted"  # stopped mid-run (page closed or rerun while streaming)


@dataclass
class LiveRun:
    """Run state as the page sees it while streaming: checkpoint values + new updates."""

    values: dict[str, Any] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    redraw: Callable[[LiveRun], None] | None = field(default=None, repr=False)

    @classmethod
    def from_state(cls, values: Mapping[str, Any],
                   redraw: Callable[[LiveRun], None] | None = None) -> LiveRun:
        return cls(dict(values), list(values.get("events", [])), redraw)

    def on_update(self, node: str, update: dict[str, Any]) -> None:
        for key, value in update.items():
            if key == "events":
                continue  # added one by one through on_event
            if key in _APPENDED:
                self.values[key] = [*self.values.get(key, []), *value]
            else:
                self.values[key] = value

    def on_event(self, event: Event) -> None:
        self.events.append(event)
        if self.redraw is not None:
            self.redraw(self)


@dataclass(frozen=True)
class RunView:
    run_id: str
    values: dict[str, Any]
    pending: dict[str, Any] | None  # spec approval payload while the run waits

    @property
    def phase(self) -> Phase:
        return phase(self.values, self.pending)


class RunController:
    """What the page's buttons do, on top of `Session`."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.topology: Topology = topology(session.graph.get_graph())
        self.stagnation = session.settings.workflow.stagnation_detection

    def view(self, run_id: str) -> RunView:
        return RunView(run_id, self.session.state(run_id), self.session.pending_spec(run_id))

    def start(self, run_id: str, request: str, *, require_approval: bool,
              live: LiveRun) -> RunResult:
        mode: Mode = "interactive" if require_approval else "auto"
        live.values.update(request=request, run_id=run_id, mode=mode)
        return self.session.start(request, mode=mode, run_id=run_id, ask_spec=pause,
                                  on_event=live.on_event, on_update=live.on_update)

    def answer(self, run_id: str, answer: dict[str, Any], live: LiveRun) -> RunResult:
        """Approve or revise the waiting spec, then stream until the end or the next pause."""
        return self.session.resume(run_id, ask_spec=answer_once(answer),
                                   on_event=live.on_event, on_update=live.on_update)

    def resume(self, run_id: str, live: LiveRun) -> RunResult:
        """Continue a run that stopped mid-stream."""
        return self.session.resume(run_id, ask_spec=pause, on_event=live.on_event,
                                   on_update=live.on_update)
