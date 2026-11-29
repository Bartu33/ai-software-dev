"""Panel contents built from the event stream and the run state (design §10.2).

Every function takes plain data (events, the state dict from the checkpoint or from the
live updates) and returns what one panel shows.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from devteam.routing import result_label
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, Spec, VerifyReport
from devteam.store import models_by_role, total_tokens

StageMark = Literal["passed", "failed", "not_run"]

# Graph node -> agent shown in the step feed. The sandbox steps are not agents, but they
# get a name of their own so every event lands somewhere.
GROUPS: Final[dict[str, tuple[str, str]]] = {
    "analyst": ("analyst", "Analyst"),
    "spec_review": ("analyst", "Analyst"),
    "developer_write": ("developer", "Developer"),
    "developer_fix": ("developer", "Developer"),
    "qa_write": ("qa", "QA"),
    "qa_fix": ("qa", "QA"),
    "make_example_tests": ("sandbox", "Verification"),
    "verify": ("sandbox", "Verification"),
    "finalize": ("finalize", "Result"),
}

# The runner's stages in order (§5.2). "collection" and test timeouts are shown as part
# of "tests"; a ruff or mypy timeout as part of its own stage.
STAGES: Final = ("syntax", "imports", "lint", "types", "tests")
DIAGNOSTICS_LIMIT: Final = 3000
MESSAGE_LIMIT: Final = 300
TERMINAL: Final = frozenset({"passed", "failed", "aborted"})


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n... ({len(text) - limit} more characters)"


# --- agent details (step feed) -------------------------------------------------


def _spec(values: Mapping[str, Any]) -> Spec | None:
    data = values.get("spec")
    return Spec.model_validate(data) if data else None


def agent_inputs(key: str, values: Mapping[str, Any]) -> list[str]:
    spec = _spec(values)
    lines: list[str] = []
    if key == "analyst":
        lines.append(f"Request: {values.get('request', '')}")
        if values.get("forced_signature"):
            lines.append(f"Required signature: {values['forced_signature']}")
        if revisions := values.get("spec_revisions", 0):
            lines.append(f"Revisions asked by the user: {revisions}")
    elif key == "developer" and spec is not None:
        lines.append(f"Spec: {spec.signature}")
        trusted = "yes" if values.get("examples_trusted") else "no"
        lines.append(f"Examples approved by the user: {trusted}")
    elif key == "qa" and spec is not None:
        lines.append(f"Spec: {len(spec.edge_cases)} edge cases, {len(spec.examples)} examples"
                     " (QA never sees the code)")
    elif key == "sandbox" and spec is not None:
        lines.append(f"Files: {SOLUTION_FILE}, {TESTS_FILE}, {EXAMPLES_FILE}")
        lines.append(f"Example tests from the spec: {len(spec.examples)}")
    return lines


def agent_summary(key: str, values: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    if key == "analyst" and (spec := _spec(values)) is not None:
        lines.append(f"{spec.title}: {spec.signature}")
        lines.append(f"{len(spec.params)} parameters, {len(spec.edge_cases)} edge cases, "
                     f"{len(spec.examples)} examples")
    elif key == "developer" and (code := values.get("code")):
        lines.append(f"{SOLUTION_FILE}: {len(code.splitlines())} lines")
        if notes := values.get("code_notes"):
            lines.append(f"Notes: {truncate(str(notes), MESSAGE_LIMIT)}")
    elif key == "qa" and (tests := values.get("tests")):
        count = sum(line.lstrip().startswith("def test_") for line in tests.splitlines())
        lines.append(f"{TESTS_FILE}: {count} test functions")
        mapped = values.get("coverage_map") or {}
        if spec := _spec(values):
            covered = sum(1 for e in spec.edge_cases if mapped.get(e.description))
            lines.append(f"Edge cases with a mapped test: {covered}/{len(spec.edge_cases)}")
    elif key == "sandbox" and values.get("history"):
        lines.append(f"Verification rounds: {len(values['history'])}")
    return lines


# --- verification panel --------------------------------------------------------------


@dataclass(frozen=True)
class StageRow:
    name: str
    mark: StageMark


@dataclass(frozen=True)
class TestRow:
    __test__ = False  # keep pytest from collecting this class

    file: str
    name: str
    outcome: str  # passed / failed / error / skipped / contested
    message: str


@dataclass(frozen=True)
class VerificationView:
    stages: list[StageRow]
    tests: list[TestRow]
    passed: int
    failed: int
    contested: int
    label: str
    failing_file: str | None
    diagnostics: str  # truncated
    style_warnings: list[str]


def failed_stage(report: VerifyReport) -> str | None:
    """The displayed stage (one of STAGES) where verification stopped, or None."""
    stage = report.stage_failed
    if stage is None:
        return None
    if stage == "collection":
        return "tests"
    if stage == "timeout":
        diagnostics = report.diagnostics.lower()
        if "ruff" in diagnostics:
            return "lint"
        if "mypy" in diagnostics:
            return "types"
        return "tests"
    return stage


def stage_rows(report: VerifyReport) -> list[StageRow]:
    failed = failed_stage(report)
    if failed is None:
        return [StageRow(name, "passed") for name in STAGES]
    index = STAGES.index(failed)
    return [StageRow(name, "passed" if i < index else "failed" if i == index else "not_run")
            for i, name in enumerate(STAGES)]


def verification_view(report_data: Mapping[str, Any], contested: Collection[str],
                      label: str = "") -> VerificationView:
    report = VerifyReport.model_validate(report_data)
    rows = [
        TestRow(file=t.file, name=t.name,
                outcome="contested" if t.key in contested else t.outcome,
                message=truncate(t.message or "", MESSAGE_LIMIT))
        for t in report.tests
    ]
    return VerificationView(
        stages=stage_rows(report),
        tests=rows,
        passed=sum(r.outcome == "passed" for r in rows),
        failed=sum(r.outcome in ("failed", "error") for r in rows),
        contested=sum(r.outcome == "contested" for r in rows),
        label=label or result_label(report, contested),
        failing_file=report.failing_file,
        diagnostics=truncate(report.diagnostics, DIAGNOSTICS_LIMIT),
        style_warnings=list(report.style_warnings),
    )


def run_verification(values: Mapping[str, Any]) -> VerificationView | None:
    """The report to show: the returned attempt once finished, else the latest round."""
    contested = values.get("contested_tests", [])
    final = values.get("final")
    if final is not None:
        if not final.get("report"):
            return None  # aborted before anything was verified
        return verification_view(final["report"], contested, str(final.get("label", "")))
    if values.get("report"):
        return verification_view(values["report"], contested)
    return None


# --- result panel --------------------------------------------------------------------


@dataclass(frozen=True)
class ResultView:
    status: str
    passed: bool
    reason: str
    label: str
    attempts: int
    tokens: int
    calls: int
    llm_time_s: float
    models: dict[str, list[str]]
    aborts: list[str]


def result_view(values: Mapping[str, Any]) -> ResultView | None:
    final = values.get("final")
    if final is None or values.get("status") not in TERMINAL:
        return None
    usage = values.get("usage", [])
    return ResultView(
        status=str(values["status"]),
        passed=values["status"] == "passed",
        reason=str(values.get("outcome_reason", "")),
        label=str(final.get("label", "")),
        attempts=int(values.get("attempt", 0)),
        tokens=total_tokens(usage),
        calls=len(usage),
        llm_time_s=round(sum(u["latency_s"] for u in usage), 1),
        models=models_by_role(usage),
        aborts=[f"{a['node']}: {a['message']}" for a in values.get("aborts", [])],
    )
