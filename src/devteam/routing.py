"""The router and related pure functions (design §5.3).

Nothing in this module calls an LLM, reads files or mutates state. Every
function is covered directly by unit tests (tests/test_routing.py).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from devteam.schemas import (
    EXAMPLES_FILE,
    SOLUTION_FILE,
    TESTS_FILE,
    Dispute,
    DisputeResolution,
    Spec,
    TestResult,
    VerifyReport,
    result_key,
)
from devteam.state import RoundSummary, Status

Route = Literal["finalize", "developer_fix", "qa_fix"]

TIMEOUT_HINT = (
    "The run timed out. Look for an infinite loop or an algorithm that is too slow "
    "for the inputs in the tests."
)

_STATIC_STAGES = ("syntax", "imports", "lint", "types")
# "solution.py" but not "test_solution.py": must follow a path separator, quote or space
_SOLUTION_IN_TRACE = re.compile(r'(^|[\\/"\'\s])solution\.py')


# --------------------------------------------------------------------- helpers


def effective_failures(report: VerifyReport, contested: Collection[str]) -> list[TestResult]:
    """Failing tests, excluding the ones marked as contested."""
    return [t for t in report.failing_tests() if t.key not in contested]


def is_passing(report: VerifyReport, contested: Collection[str]) -> bool:
    if report.stage_failed is None:
        return not report.failing_tests()
    if report.stage_failed != "tests":
        return False
    # The test stage failed, but if every failing test is contested it counts as passed.
    # A report that says "tests" but lists no failing test is inconsistent: not a pass.
    return bool(report.failing_tests()) and not effective_failures(report, contested)


def fingerprint(*parts: str) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:16]


def is_stagnant(history: Sequence[RoundSummary]) -> bool:
    """Stagnation: no file changed over the last two rounds and the same tests failed.

    It does not count if a dispute was raised before the last round: code staying
    the same during a dispute round is expected, and dispute arbitration
    (`contested`) must be allowed to do its job.
    """
    if len(history) < 2:
        return False
    last, prev = history[-1], history[-2]
    return (
        not last["disputed"]
        and last["fingerprint"] == prev["fingerprint"]
        and last["failing"] == prev["failing"]
    )


def score_report(
    report: VerifyReport, contested: Collection[str], attempt: int
) -> tuple[bool, float, int]:
    """Sort key for the "best attempt": larger is better (§5.3)."""
    if report.stage_failed not in (None, "tests"):
        return (False, 0.0, -attempt)
    examples = [t for t in report.tests if t.file == EXAMPLES_FILE and t.key not in contested]
    examples_ok = bool(examples) and all(t.outcome == "passed" for t in examples)
    own = [t for t in report.tests if t.file == TESTS_FILE and t.key not in contested]
    ratio = sum(t.outcome == "passed" for t in own) / len(own) if own else 0.0
    return (examples_ok, round(ratio, 6), -attempt)


def result_label(report: VerifyReport, contested: Collection[str]) -> str:
    examples = [t for t in report.tests if t.file == EXAMPLES_FILE and t.key not in contested]
    own = [t for t in report.tests if t.file == TESTS_FILE and t.key not in contested]
    if report.stage_failed not in (None, "tests"):
        return f"verification stopped at the '{report.stage_failed}' stage"
    ex_ok = examples and all(t.outcome == "passed" for t in examples)
    passed = sum(t.outcome == "passed" for t in own)
    label = f"examples {'✓' if ex_ok else '✗'}, {passed}/{len(own)} tests passed"
    if contested:
        label += f", {len(contested)} contested"
    return label


def filter_report_for_qa(report: VerifyReport) -> VerifyReport:
    """QA only sees the part of the report about its own test file (§4.3)."""
    own_file = report.failing_file == TESTS_FILE
    return report.model_copy(
        update={
            "tests": [t for t in report.tests if t.file == TESTS_FILE],
            "diagnostics": report.diagnostics if own_file else "",
            "failing_file": report.failing_file if own_file else None,
            "style_warnings": [],
        }
    )


# --------------------------------------------------------------------- routing


def route_failure(report: VerifyReport, function_name: str) -> Route:
    """Send a failing report to the right agent, based on where the error comes from."""
    stage, file = report.stage_failed, report.failing_file

    if stage in _STATIC_STAGES:
        if file in (SOLUTION_FILE, None):
            return "developer_fix"
        if file == TESTS_FILE:
            return "qa_fix"
        # Static error in test_examples.py: a generator bug that no agent can fix.
        return "finalize"

    if stage == "collection":
        diag = report.diagnostics
        if f"cannot import name '{function_name}'" in diag or _SOLUTION_IN_TRACE.search(diag):
            return "developer_fix"  # contract violation, or the code crashed on import
        if file == TESTS_FILE:
            return "qa_fix"
        return "developer_fix"

    # "timeout", "tests" or an inconsistent report: look on the code side.
    return "developer_fix"


@dataclass(frozen=True)
class Decision:
    route: Route
    status: Status
    reason: str


def evaluate(state: Mapping[str, Any], *, stagnation_detection: bool = True) -> Decision:
    """Decision after `verify`. Used by both the router and `finalize`."""
    report = VerifyReport.model_validate(state["report"])
    contested = state.get("contested_tests", [])

    if is_passing(report, contested):
        reason = "passed_with_contested" if report.failing_tests() else "all_passed"
        return Decision("finalize", "passed", reason)
    if state.get("attempt", 0) >= state.get("max_attempts", 3):
        return Decision("finalize", "failed", "max_attempts")
    if stagnation_detection and is_stagnant(state.get("history", [])):
        return Decision("finalize", "failed", "stagnation")

    function_name = Spec.model_validate(state["spec"]).function_name
    route = route_failure(report, function_name)
    if route == "finalize":
        return Decision("finalize", "aborted", "example_tests_invalid")
    return Decision(route, "running", "fix")


# ---------------------------------------------------------- dispute arbitration


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def spec_contains(spec: Spec, quote: str) -> bool:
    """Does the quote in a dispute actually appear in the spec?"""
    needle = _normalize(quote)
    if not needle:
        return False
    return any(needle in _normalize(s) for s in _strings(spec.model_dump()))


@dataclass
class DisputeTriage:
    to_qa: list[Dispute] = field(default_factory=list)
    to_contested: list[Dispute] = field(default_factory=list)
    rejected: list[tuple[Dispute, str]] = field(default_factory=list)


def triage_disputes(
    disputes: Sequence[Dispute],
    *,
    spec: Spec,
    failing_keys: Collection[str],
    contested: Collection[str],
    examples_trusted: bool,
) -> DisputeTriage:
    """Filter the Developer's disputes in code (§4.2, §5.3)."""
    triage = DisputeTriage()
    seen: set[str] = set()
    for d in disputes:
        key = result_key(d.test_file, d.test_name)
        if key in seen or key in contested:
            continue
        seen.add(key)
        if key not in failing_keys:
            triage.rejected.append((d, "this test is not failing"))
        elif not spec_contains(spec, d.spec_quote):
            triage.rejected.append((d, "quote not found in the spec"))
        elif d.test_file == EXAMPLES_FILE:
            if examples_trusted:
                triage.rejected.append((d, "the user approved the example tests"))
            else:
                triage.to_contested.append(d)
        else:
            triage.to_qa.append(d)
    return triage


@dataclass
class ResolutionOutcome:
    dispute_counts: dict[str, int]
    contested: list[str]
    accepted: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    newly_contested: list[str] = field(default_factory=list)


def apply_resolutions(
    disputes: Sequence[Dispute],
    resolutions: Sequence[DisputeResolution],
    *,
    dispute_counts: Mapping[str, int],
    contested: Sequence[str],
    max_disputes_per_test: int,
) -> ResolutionOutcome:
    """Apply QA's decisions. A dispute left unanswered counts as rejected."""
    by_name = {r.test_name: r for r in resolutions}
    out = ResolutionOutcome(dispute_counts=dict(dispute_counts), contested=list(contested))
    for d in disputes:
        key = result_key(d.test_file, d.test_name)
        resolution = by_name.get(d.test_name)
        if resolution is not None and resolution.accepted:
            out.accepted.append(key)
            continue
        out.rejected.append(key)
        out.dispute_counts[key] = out.dispute_counts.get(key, 0) + 1
        if out.dispute_counts[key] >= max_disputes_per_test and key not in out.contested:
            out.contested.append(key)
            out.newly_contested.append(key)
    return out
