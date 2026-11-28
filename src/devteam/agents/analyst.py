"""Analyst agent: request -> `Spec` (design §4.1)."""

from __future__ import annotations

import ast

from devteam.agents.base import LLMAgent, load_prompt, spec_json
from devteam.policy import import_problem
from devteam.ports import AgentResult
from devteam.schemas import Spec, parse_signature
from devteam.settings import PolicySettings


def same_signature(a: str, b: str) -> bool:
    """Equal up to formatting (spaces, a trailing colon)."""
    try:
        return ast.dump(parse_signature(a)) == ast.dump(parse_signature(b))
    except ValueError:
        return False


def check_spec(
    spec: Spec, forced_signature: str | None, policy: PolicySettings | None = None
) -> list[str]:
    policy = policy or PolicySettings()
    problems = [
        f"`allowed_imports` lists `{module}`, which the sandbox rejects: {why}"
        for module in spec.allowed_imports
        if (why := import_problem(module, policy)) is not None
    ]
    if forced_signature is not None and not same_signature(spec.signature, forced_signature):
        problems.append(
            f"`signature` must be exactly `{forced_signature}` (the task fixes it), "
            f"got `{spec.signature}`; `function_name` must match it too"
        )
    return problems


class Analyst(LLMAgent):
    role = "analyst"

    def analyze(
        self,
        request: str,
        *,
        feedback: str | None,
        previous: Spec | None,
        forced_signature: str | None,
    ) -> AgentResult[Spec]:
        extra: list[str] = []
        if forced_signature:
            extra.append(
                "The signature is fixed by the task. Use it exactly, character for "
                f"character:\n{forced_signature}"
            )
        if feedback:
            if previous is not None:
                extra.append(f"Your previous specification:\n{spec_json(previous)}")
            extra.append(
                "The user asked for changes. Revise the specification according to this "
                f"feedback and keep everything the feedback does not touch:\n{feedback}"
            )
        messages = load_prompt("analyst").messages(
            request=request, extra="\n\n".join(extra) or "(none)"
        )
        return self._ask(
            Spec, messages, lambda spec: check_spec(spec, forced_signature, self.policy)
        )
