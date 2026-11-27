"""Per-run token counter and budget check (design §9.6).

Every successful LLM call of a run is recorded here. Once the total passes
`workflow.token_budget_per_run`, `BudgetExceeded` is raised and the run is "aborted".
"""

from __future__ import annotations

import threading
from typing import Literal

from devteam.state import Usage


class BudgetExceeded(RuntimeError):
    status: Literal["aborted"] = "aborted"

    def __init__(self, used: int, budget: int) -> None:
        super().__init__(f"Token budget exceeded: {used} > {budget} tokens for this run")
        self.used = used
        self.budget = budget
        self.usage: list[Usage] = []  # calls of the agent not yet in the graph state



class UsageCounter:
    """Thread-safe: Developer and QA record from parallel graph branches."""

    def __init__(self, budget: int) -> None:
        self.budget = budget
        self._entries: list[Usage] = []
        self._lock = threading.Lock()

    def record(
        self, node: str, model: str, input_tokens: int, output_tokens: int, latency_s: float
    ) -> Usage:
        entry = Usage(
            node=node,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_s=latency_s,
        )
        with self._lock:
            self._entries.append(entry)
        return entry

    def restore(self, entries: list[Usage]) -> None:
        """Add calls made earlier in the run (rebuilding the counter after a restart)."""
        with self._lock:
            self._entries.extend(entries)

    @property
    def entries(self) -> list[Usage]:
        with self._lock:
            return list(self._entries)

    @property
    def total_tokens(self) -> int:
        with self._lock:
            return sum(e["input_tokens"] + e["output_tokens"] for e in self._entries)

    @property
    def exceeded(self) -> bool:
        return self.total_tokens > self.budget

    def check(self) -> None:
        """Raise `BudgetExceeded` once the run has used more than its budget."""
        used = self.total_tokens
        if used > self.budget:
            raise BudgetExceeded(used, self.budget)
