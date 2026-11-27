"""Analyst and spec approval nodes (design §4.1, §7)."""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from devteam.events import event
from devteam.nodes import ABORT_ERRORS, Node, NodeUpdate, aborted, agent_scope
from devteam.ports import Deps
from devteam.schemas import Spec
from devteam.state import DevState


def make_analyst_node(deps: Deps) -> Node:
    def analyst(state: DevState) -> NodeUpdate:
        feedback = state.get("spec_feedback")
        previous = Spec.model_validate(state["spec"]) if feedback and state.get("spec") else None
        try:
            with agent_scope(state):
                result = deps.analyst.analyze(
                    state["request"],
                    feedback=feedback,
                    previous=previous,
                    forced_signature=state.get("forced_signature"),
                )
        except ABORT_ERRORS as exc:
            return aborted("analyst", exc)
        spec = result.output
        return {
            "spec": spec.model_dump(),
            "events": [
                event("analyst", "end", f"Spec ready: {spec.signature}",
                      {"revision": state.get("spec_revisions", 0)})
            ],
            "usage": result.usage,
        }

    return analyst


def make_spec_review_node(deps: Deps) -> Node:
    wf = deps.settings.workflow

    def spec_review(state: DevState) -> NodeUpdate:
        # Note: after an interrupt is resumed, this node runs again from the top,
        # so nothing with side effects may happen before the interrupt.
        if not wf.require_spec_approval or state.get("mode") != "interactive":
            return {
                "spec_feedback": None,
                "examples_trusted": False,
                "events": [event("spec_review", "info", "Spec approval skipped")],
            }

        revisions = state.get("spec_revisions", 0)
        answer: dict[str, Any] = interrupt({"spec": state["spec"], "revision": revisions})

        if answer.get("approved"):
            return {
                "spec_feedback": None,
                "examples_trusted": True,
                "events": [event("spec_review", "end", "User approved the spec")],
            }
        if revisions >= wf.max_spec_revisions:
            return {
                "spec_feedback": None,
                "examples_trusted": False,
                "events": [
                    event("spec_review", "info",
                          "No revisions left; continuing with the latest spec")
                ],
            }
        return {
            "spec_feedback": str(answer.get("feedback", "")).strip() or "Revise the spec.",
            "spec_revisions": revisions + 1,
            "events": [event("spec_review", "info", "User requested changes")],
        }

    return spec_review
