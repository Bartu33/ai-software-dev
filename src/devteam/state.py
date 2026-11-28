"""Shared state of the graph (design §6).

The state holds plain dicts produced by `model_dump()`, not Pydantic objects,
so the SQLite checkpointer can serialize everything without extra work.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, NotRequired, TypedDict

Mode = Literal["interactive", "auto", "benchmark"]
Status = Literal["running", "passed", "failed", "aborted"]


class Event(TypedDict):
    ts: float
    node: str
    kind: Literal["start", "end", "info", "error"]
    message: str
    data: dict[str, Any] | None


class Usage(TypedDict):
    node: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_s: float


class Snapshot(TypedDict):
    code: str
    tests: str
    example_tests: str
    report: dict[str, Any]
    score: tuple[bool, float, int]


class RoundSummary(TypedDict):
    """Short summary of one verification round; used by the Developer and stagnation check."""

    attempt: int
    stage_failed: str | None
    failing: list[str]  # result_key list (contested tests excluded)
    fingerprint: str  # hash of code + tests; unchanged if nothing was edited
    disputed: bool  # whether the fix before this round raised a dispute
    passed: int
    failed: int


class Abort(TypedDict):
    """Why an agent node stopped the run (budget, no model, invalid output)."""

    node: str
    reason: str  # "budget_exceeded" | "all_models_failed" | "invalid_agent_output"
    message: str
    # all_models_failed only: a model hit 429/5xx/timeout, so the same run may work later
    transient: NotRequired[bool]


class FinalOutput(TypedDict):
    code: str
    tests: str
    example_tests: str
    report: dict[str, Any]
    label: str


class DevState(TypedDict, total=False):
    # input
    request: str
    run_id: str
    mode: Mode
    forced_signature: str | None  # set from the task file in benchmark mode (§15.1)
    # analysis
    spec: dict[str, Any]
    spec_feedback: str | None
    spec_revisions: int
    examples_trusted: bool
    # production
    code: str
    code_notes: str
    tests: str
    coverage_map: dict[str, list[str]]
    example_tests: str
    disputes: list[dict[str, Any]]
    dispute_counts: dict[str, int]
    contested_tests: list[str]
    last_fix_disputed: bool
    # verification
    report: dict[str, Any] | None
    history: list[RoundSummary]
    attempt: int
    max_attempts: int
    best: Snapshot | None
    # result
    status: Status
    outcome_reason: str
    final: FinalOutput | None
    # fields written by parallel nodes need a reducer
    events: Annotated[list[Event], operator.add]
    usage: Annotated[list[Usage], operator.add]
    aborts: Annotated[list[Abort], operator.add]  # parallel branches may abort together
