"""Final node (design §5.3, "best attempt")."""

from __future__ import annotations

from devteam.events import event
from devteam.nodes import Node, NodeUpdate
from devteam.ports import Deps
from devteam.routing import evaluate, result_label
from devteam.schemas import VerifyReport
from devteam.state import DevState, FinalOutput

_REASONS = {
    "all_passed": "All tests passed",
    "passed_with_contested": "All tests passed except the contested ones",
    "max_attempts": "Out of attempts; returning the best attempt",
    "stagnation": "No progress (stagnation); returning the best attempt",
    "example_tests_invalid": "Generated example tests are invalid; run aborted",
}


def make_finalize_node(deps: Deps) -> Node:
    stagnation = deps.settings.workflow.stagnation_detection

    def finalize(state: DevState) -> NodeUpdate:
        decision = evaluate(state, stagnation_detection=stagnation)
        contested = state.get("contested_tests", [])
        best = state.get("best")

        if decision.status != "passed" and best is not None:
            code, tests, example_tests = best["code"], best["tests"], best["example_tests"]
            report_data = best["report"]
        else:
            code, tests = state.get("code", ""), state.get("tests", "")
            example_tests = state.get("example_tests", "")
            report_data = state.get("report") or {}
        report = VerifyReport.model_validate(report_data)
        final = FinalOutput(
            code=code,
            tests=tests,
            example_tests=example_tests,
            report=report_data,
            label=result_label(report, contested),
        )
        reason = _REASONS.get(decision.reason, decision.reason)
        message = f"{reason} ({final['label']})"
        return {
            "status": decision.status,
            "outcome_reason": decision.reason,
            "final": final,
            "events": [
                event("finalize", "end", message)
                if decision.status == "passed"
                else event("finalize", "error", message)
            ],
        }

    return finalize
