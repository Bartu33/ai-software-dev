"""Single-call baseline for the benchmark (configuration B0, design §15.2).

One call to the Developer role's model chain with only the request and the forced
signature: no Analyst, no specification, no tests and no fix loop. It uses the same models
as the Developer of the full system, so the comparison measures the workflow, not the
model.

Like every agent it may send ONE repair call when the answer cannot be used at all (no
structured output, code that does not parse, no function of the right name, a banned
import; §9.8). The repair checks only the form, never the behavior, so B0 stays a
single-shot baseline; the benchmark's `calls` column shows when a repair happened.
"""

from __future__ import annotations

from devteam.agents.base import LLMAgent, load_prompt
from devteam.agents.developer import check_source
from devteam.ports import AgentResult
from devteam.schemas import CodeArtifact, parse_signature

NODE = "baseline"


class BaselineDeveloper(LLMAgent):
    role = "developer"

    def node_name(self, fix_mode: bool) -> str:
        return NODE

    def write(self, request: str, signature: str) -> AgentResult[CodeArtifact]:
        function_name = parse_signature(signature).name
        messages = load_prompt("baseline_write").messages(
            request=request, signature=signature.strip().removesuffix(":"),
            function_name=function_name,
        )

        def check(art: CodeArtifact) -> list[str]:
            problems = check_source(art.code, function_name, self.policy)
            if art.disputes:
                problems.append("`disputes` must be empty")
            return problems

        return self._ask(CodeArtifact, messages, check)
