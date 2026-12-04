"""Nodes that produce code and tests (design §4.2, §4.3, §5.1, §5.3).

The `*_write` nodes are for the first draft and feed the join before `verify`.
The `*_fix` nodes are for fix rounds and connect to `verify` directly.
§7 explains why they are separate.
"""

from __future__ import annotations

from devteam.events import event
from devteam.execution.example_tests import PLACEHOLDER, render_example_tests
from devteam.execution.test_sources import extract_test_source
from devteam.nodes import ABORT_ERRORS, Node, NodeUpdate, aborted, agent_scope
from devteam.ports import Deps, DeveloperFixContext, QAFixContext
from devteam.routing import (
    TIMEOUT_HINT,
    apply_resolutions,
    effective_failures,
    filter_report_for_qa,
    triage_disputes,
)
from devteam.schemas import (
    EXAMPLES_FILE,
    TESTS_FILE,
    Dispute,
    Spec,
    VerifyReport,
    result_key,
)
from devteam.state import DevState


def make_developer_write_node(deps: Deps) -> Node:
    def developer_write(state: DevState) -> NodeUpdate:
        spec = Spec.model_validate(state["spec"])
        try:
            with agent_scope(state):
                result = deps.developer.write(spec)
        except ABORT_ERRORS as exc:
            return aborted("developer_write", exc)
        return {
            "code": result.output.code,
            "code_notes": result.output.notes,
            "events": [event("developer_write", "end", "Developer wrote the first draft")],
            "usage": result.usage,
        }

    return developer_write


def make_qa_write_node(deps: Deps) -> Node:
    sees_code = deps.settings.workflow.qa_sees_code

    def qa_write(state: DevState) -> NodeUpdate:
        spec = Spec.model_validate(state["spec"])
        if sees_code and state.get("aborts"):
            return {}  # F-see: QA runs after the Developer, who ended the run
        try:
            with agent_scope(state):
                if sees_code:  # benchmark configuration F-see (§15.2)
                    result = deps.qa.write(spec, code=state.get("code", ""))
                else:
                    result = deps.qa.write(spec)
        except ABORT_ERRORS as exc:
            return aborted("qa_write", exc)
        art = result.output
        how = "after reading the code" if sees_code else "without seeing the code"
        events = [event("qa_write", "end", f"QA wrote the tests ({how})")]
        missing = [
            e.description for e in spec.edge_cases if not art.coverage_map.get(e.description)
        ]
        if missing:
            events.append(
                event("qa_write", "info", f"{len(missing)} edge case(s) have no mapped test",
                      {"missing": missing})
            )
        return {
            "tests": art.code,
            "coverage_map": art.coverage_map,
            "events": events,
            "usage": result.usage,
        }

    return qa_write


def make_example_tests_node(deps: Deps) -> Node:
    def make_example_tests(state: DevState) -> NodeUpdate:
        spec = Spec.model_validate(state["spec"])
        if not deps.settings.workflow.example_tests:  # benchmark configuration F-noex
            return {
                "example_tests": PLACEHOLDER,
                "events": [event("make_example_tests", "end",
                                 "Example tests are off; placeholder file only")],
            }
        return {
            "example_tests": render_example_tests(spec),
            "events": [
                event("make_example_tests", "end",
                      f"Generated {len(spec.examples)} example tests")
            ],
        }

    return make_example_tests


def make_developer_fix_node(deps: Deps) -> Node:
    def developer_fix(state: DevState) -> NodeUpdate:
        spec = Spec.model_validate(state["spec"])
        report = VerifyReport.model_validate(state["report"])
        contested = list(state.get("contested_tests", []))
        attempt = state.get("attempt", 0) + 1

        failing = effective_failures(report, contested)
        sources_by_file = {TESTS_FILE: state.get("tests", ""),
                           EXAMPLES_FILE: state.get("example_tests", "")}
        failing_sources = {
            t.key: src
            for t in failing
            if (src := extract_test_source(sources_by_file.get(t.file, ""), t.name)) is not None
        }
        examples_trusted = state.get("examples_trusted", False)
        ctx = DeveloperFixContext(
            spec=spec,
            code=state.get("code", ""),
            report=report,
            failing_test_sources=failing_sources,
            history=list(state.get("history", [])),
            hint=TIMEOUT_HINT if report.stage_failed == "timeout" else None,
            examples_trusted=examples_trusted,
        )
        try:
            with agent_scope(state):
                result = deps.developer.fix(ctx)
        except ABORT_ERRORS as exc:
            return aborted("developer_fix", exc)
        art = result.output

        triage = triage_disputes(
            art.disputes,
            spec=spec,
            failing_keys={t.key for t in failing},
            contested=contested,
            examples_trusted=examples_trusted,
        )
        events = [event("developer_fix", "end", f"Developer fixed the code (attempt {attempt})",
                        {"notes": art.notes})]
        for d, why in triage.rejected:
            events.append(event("developer_fix", "info",
                                f"Dispute rejected: {d.test_name} ({why})"))
        for d in triage.to_contested:
            contested.append(result_key(d.test_file, d.test_name))
            events.append(event("developer_fix", "info",
                                f"Dispute on unapproved example: {d.test_name} marked contested"))
        if triage.to_qa:
            events.append(event("developer_fix", "info",
                                f"Sent {len(triage.to_qa)} dispute(s) to QA"))
        return {
            "attempt": attempt,
            "code": art.code,
            "code_notes": art.notes,
            "disputes": [d.model_dump() for d in triage.to_qa],
            "contested_tests": contested,
            "last_fix_disputed": bool(triage.to_qa or triage.to_contested),
            "events": events,
            "usage": result.usage,
        }

    return developer_fix


def make_qa_fix_node(deps: Deps) -> Node:
    wf = deps.settings.workflow

    def qa_fix(state: DevState) -> NodeUpdate:
        spec = Spec.model_validate(state["spec"])
        report = VerifyReport.model_validate(state["report"])
        disputes = [Dispute.model_validate(d) for d in state.get("disputes", [])]
        # In a dispute round developer_fix already counted the round; count it only
        # when we came straight from verify.
        from_dispute = bool(disputes)
        attempt = state.get("attempt", 0) + (0 if from_dispute else 1)

        ctx = QAFixContext(
            spec=spec,
            tests=state.get("tests", ""),
            report=filter_report_for_qa(report),
            disputes=disputes,
        )
        try:
            with agent_scope(state):
                if wf.qa_sees_code:  # benchmark configuration F-see (§15.2)
                    result = deps.qa.fix(ctx, code=state.get("code", ""))
                else:
                    result = deps.qa.fix(ctx)
        except ABORT_ERRORS as exc:
            return aborted("qa_fix", exc)
        art = result.output

        outcome = apply_resolutions(
            disputes,
            art.dispute_resolutions,
            dispute_counts=state.get("dispute_counts", {}),
            contested=state.get("contested_tests", []),
            max_disputes_per_test=wf.max_disputes_per_test,
        )
        events = [event("qa_fix", "end", "QA updated the tests")]
        if outcome.accepted:
            events.append(event("qa_fix", "info", f"Dispute accepted: {outcome.accepted}"))
        if outcome.rejected:
            events.append(event("qa_fix", "info", f"Dispute rejected: {outcome.rejected}"))
        if outcome.newly_contested:
            events.append(event("qa_fix", "info",
                                f"Marked as contested: {outcome.newly_contested}"))
        return {
            "attempt": attempt,
            "tests": art.code,
            "coverage_map": art.coverage_map or state.get("coverage_map", {}),
            "disputes": [],
            "dispute_counts": outcome.dispute_counts,
            "contested_tests": outcome.contested,
            "last_fix_disputed": from_dispute,
            "events": events,
            "usage": result.usage,
        }

    return qa_fix
