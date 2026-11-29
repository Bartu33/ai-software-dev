"""Finding the `RunContext` of the run a node belongs to (design §9.6, §9.4).

`Deps` is built once and shared by every run, and the agent Protocols take no run id.
So a node opens a `run_scope` around its agent call, and the agent looks up the run's
context in the `RunRegistry`:

- all calls of a run (also the parallel Developer and QA branches) get the same context;
- a context that is not in memory (a new process resumed the run after an interrupt, or
  it was evicted) is rebuilt from the `usage` list in the graph state: the tokens count
  against the budget again, and the Developer/QA models used give back their families.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from devteam.llm.factory import PARTNER_ROLE, RunContext
from devteam.settings import Role, Settings
from devteam.state import Usage

# Usage entries name the role in `node`; the family rule is only between Developer and QA.
_PAIRED: dict[str, Role] = {role: role for role in PARTNER_ROLE}


@dataclass(frozen=True)
class RunScope:
    run_id: str
    usage: Sequence[Usage]  # the run's usage so far, as stored in the graph state
    attempt: int = 0  # fix rounds finished so far; only for the LLM call log


_current: ContextVar[RunScope | None] = ContextVar("devteam_run_scope", default=None)


@contextmanager
def run_scope(run_id: str, usage: Sequence[Usage] = (), attempt: int = 0) -> Iterator[RunScope]:
    """Mark the agent calls inside the block as belonging to `run_id`."""
    scope = RunScope(run_id, tuple(usage), attempt)
    token = _current.set(scope)
    try:
        yield scope
    finally:
        _current.reset(token)


def current_scope() -> RunScope:
    scope = _current.get()
    if scope is None:
        raise RuntimeError("agent called outside a run scope (use devteam.llm.runs.run_scope)")
    return scope


class RunRegistry:
    """One `RunContext` per run id. Keeps the most recent `max_runs`; older ones are
    rebuilt from the state if they come back."""

    def __init__(self, settings: Settings, *, max_runs: int = 32) -> None:
        self.settings = settings
        self.max_runs = max_runs
        self._runs: OrderedDict[str, RunContext] = OrderedDict()
        self._lock = threading.Lock()
        self._families: dict[tuple[str, str], str] = {
            (role, spec.key): spec.family
            for role, specs in settings.models.items()
            for spec in specs
        }

    def get(self, scope: RunScope) -> RunContext:
        with self._lock:
            run = self._runs.get(scope.run_id)
            if run is None:
                run = self._rebuild(scope.usage)
                self._runs[scope.run_id] = run
                while len(self._runs) > self.max_runs:
                    self._runs.popitem(last=False)
            else:
                self._runs.move_to_end(scope.run_id)
            return run

    def current(self) -> RunContext:
        return self.get(current_scope())

    def _rebuild(self, usage: Sequence[Usage]) -> RunContext:
        run = RunContext(self.settings.workflow.token_budget_per_run)
        run.usage.restore(list(usage))
        for entry in usage:
            role = _PAIRED.get(entry["node"])
            family = self._families.get((entry["node"], entry["model"]))
            if role is not None and family is not None:
                run.mark_used(role, family)
        return run
