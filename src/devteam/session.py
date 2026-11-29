"""Running a request through the graph with persistence (design §7, §10.1, §11).

The interface (CLI now, Streamlit in Phase 5) only supplies two callbacks:

- `on_event(event)`: called for every event as it happens;
- `ask_spec(payload)`: called at the spec approval interrupt; returns
  `{"approved": True}`, `{"approved": False, "feedback": "..."}`, or `None` to pause.

`on_update(node, values)` is optional: it receives each node's raw state update (spec,
code, report ...) before that node's events, for interfaces that show more than the
event messages while the run streams (the Streamlit timeline). The checkpoint of a step
is not reliably written yet when its update arrives, so it cannot be read instead.

A paused or interrupted run can be resumed later by its id: the graph state lives in the
SQLite checkpointer, the run's files in `RunStore`.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from langgraph.types import Command

from devteam.graph import DevGraph, build_graph, initial_state, run_config, sqlite_checkpointer
from devteam.ports import Deps
from devteam.settings import Settings
from devteam.state import Event, Mode
from devteam.store import RunStore, models_by_role, total_tokens

SpecAnswer = dict[str, Any] | None
OnEvent = Callable[[Event], None]
OnUpdate = Callable[[str, dict[str, Any]], None]
AskSpec = Callable[[dict[str, Any]], SpecAnswer]
Outcome = Literal["finished", "paused"]


@dataclass
class RunResult:
    run_id: str
    outcome: Outcome  # "paused": stopped at spec approval, resume later
    state: dict[str, Any] = field(default_factory=dict)
    output_dir: Path | None = None
    duration_s: float = 0.0

    @property
    def status(self) -> str:
        return str(self.state.get("status", "running"))


class Session:
    def __init__(self, deps: Deps, settings: Settings, *, graph: DevGraph | None = None) -> None:
        self.settings = settings
        self.store = RunStore(settings.output.runs_dir)
        self.graph = graph or build_graph(deps, sqlite_checkpointer(settings.output.checkpoints))

    def start(
        self,
        request: str,
        *,
        mode: Mode,
        on_event: OnEvent,
        ask_spec: AskSpec,
        forced_signature: str | None = None,
        on_update: OnUpdate | None = None,
        run_id: str | None = None,
    ) -> RunResult:
        """`run_id` lets an interface know the id before the run streams (default: new)."""
        state = initial_state(request, settings=self.settings, mode=mode, run_id=run_id,
                              forced_signature=forced_signature)
        run_id = state["run_id"]
        self.store.save_meta(run_id, request=request, mode=mode, status="running")
        return self._drive(run_id, state, on_event, ask_spec, on_update)

    def resume(self, run_id: str, *, on_event: OnEvent, ask_spec: AskSpec,
               on_update: OnUpdate | None = None) -> RunResult:
        """Continue a paused or interrupted run; a finished run is returned as it is."""
        snapshot = self.graph.get_state(run_config(run_id, self.settings))
        if not snapshot.values:
            raise KeyError(f"no checkpoint for run {run_id!r}")
        # `next` is also empty when every task of a parallel step had written but the step
        # was not committed yet (stopped while its updates were streaming); the pending
        # tasks are still listed then, and streaming on applies their writes.
        if not snapshot.next and not snapshot.tasks:
            return RunResult(run_id, "finished", dict(snapshot.values),
                             self._existing_output(run_id))
        if snapshot.interrupts:  # stopped at spec approval: ask again
            answer = ask_spec(snapshot.interrupts[0].value)
            if answer is None:
                return RunResult(run_id, "paused", dict(snapshot.values))
            return self._drive(run_id, Command(resume=answer), on_event, ask_spec, on_update)
        self.store.save_meta(run_id, status="running")
        return self._drive(run_id, None, on_event, ask_spec, on_update)  # interrupted mid-run

    def state(self, run_id: str) -> dict[str, Any]:
        return dict(self.graph.get_state(run_config(run_id, self.settings)).values)

    def snapshots(self, run_id: str) -> list[dict[str, Any]]:
        """The run's state after every step, oldest first (the attempt diffs need the code
        and tests of each round; the state only keeps the latest)."""
        history = self.graph.get_state_history(run_config(run_id, self.settings))
        return [dict(s.values) for s in reversed(list(history)) if s.values]

    def pending_spec(self, run_id: str) -> dict[str, Any] | None:
        """The spec approval payload if the run is waiting for an answer, else None."""
        snapshot = self.graph.get_state(run_config(run_id, self.settings))
        if snapshot.next and snapshot.interrupts:
            payload: dict[str, Any] = snapshot.interrupts[0].value
            return payload
        return None

    # -----------------------------------------------------------------------------------

    def _drive(self, run_id: str, first_input: Any, on_event: OnEvent,
               ask_spec: AskSpec, on_update: OnUpdate | None = None) -> RunResult:
        cfg = run_config(run_id, self.settings)
        start = time.monotonic()
        graph_input = first_input
        try:
            while True:
                pending: dict[str, Any] | None = None
                for update in self.graph.stream(graph_input, cfg, stream_mode="updates"):
                    for node, values in update.items():
                        if node == "__interrupt__":
                            pending = values[0].value
                        if node.startswith("__"):  # also "__metadata__" of replayed steps
                            continue
                        if on_update is not None:
                            on_update(node, dict(values or {}))
                        for event in (values or {}).get("events", []):
                            self.store.append_event(run_id, event)
                            on_event(event)
                if pending is None:
                    break
                answer = ask_spec(pending)
                if answer is None:
                    elapsed = time.monotonic() - start
                    self.store.save_meta(run_id, status="waiting_for_approval",
                                         duration_s=self._duration(run_id, elapsed))
                    return RunResult(run_id, "paused", self.state(run_id), duration_s=elapsed)
                graph_input = Command(resume=answer)
        except KeyboardInterrupt:
            self.store.save_meta(run_id, status="interrupted")
            raise

        elapsed = time.monotonic() - start
        values = self.state(run_id)
        output = self.store.write_output(run_id, values)
        usage = values.get("usage", [])
        final = values.get("final") or {}
        self.store.save_meta(
            run_id,
            status=values.get("status"),
            outcome_reason=values.get("outcome_reason"),
            label=final.get("label"),
            attempts=values.get("attempt", 0),
            tokens=total_tokens(usage),
            models=models_by_role(usage),
            duration_s=self._duration(run_id, elapsed),
        )
        return RunResult(run_id, "finished", values, output, elapsed)

    def _duration(self, run_id: str, elapsed: float) -> float:
        """Time of the run so far: earlier parts (before a pause) plus this one. The time a
        paused run waits for its spec approval (the page) is not counted."""
        meta = self.store.load_meta(run_id) or {}
        return round(float(meta.get("duration_s") or 0.0) + elapsed, 1)

    def _existing_output(self, run_id: str) -> Path | None:
        out = self.store.output_dir(run_id)
        return out if out.is_dir() else None
