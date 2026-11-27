"""Verification node (design §5.2, §5.3)."""

from __future__ import annotations

from devteam.events import event
from devteam.nodes import Node, NodeUpdate
from devteam.ports import Deps
from devteam.routing import effective_failures, fingerprint, result_label, score_report
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, Spec
from devteam.state import DevState, RoundSummary, Snapshot


def make_verify_node(deps: Deps) -> Node:
    def verify(state: DevState) -> NodeUpdate:
        # verify is also the join after the parallel writers: if one of them aborted the
        # run, nothing is verified and the router goes straight to finalize.
        if state.get("aborts"):
            return {}
        spec = Spec.model_validate(state["spec"])
        code = state.get("code", "")
        tests = state.get("tests", "")
        example_tests = state.get("example_tests", "")
        files = {SOLUTION_FILE: code, TESTS_FILE: tests, EXAMPLES_FILE: example_tests}

        report = deps.sandbox.verify(files, spec.function_name)

        contested = state.get("contested_tests", [])
        attempt = state.get("attempt", 0)
        summary = RoundSummary(
            attempt=attempt,
            stage_failed=report.stage_failed,
            failing=sorted(t.key for t in effective_failures(report, contested)),
            fingerprint=fingerprint(code, tests, example_tests),
            disputed=state.get("last_fix_disputed", False),
            passed=report.passed,
            failed=report.failed,
        )

        score = score_report(report, contested, attempt)
        best = state.get("best")
        if best is None or score > tuple(best["score"]):
            best = Snapshot(code=code, tests=tests, example_tests=example_tests,
                            report=report.model_dump(), score=score)

        stage = report.stage_failed or "all passed"
        return {
            "report": report.model_dump(),
            "history": [*state.get("history", []), summary],
            "best": best,
            "events": [
                event("verify", "end",
                      f"Verification: {stage} - {result_label(report, contested)}",
                      {"stage_failed": report.stage_failed, "passed": report.passed,
                       "failed": report.failed})
            ],
        }

    return verify
