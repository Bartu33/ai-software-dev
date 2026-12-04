"""Single agent that writes both the code and its tests (configuration B1, design §15.2).

The same model writes `solution.py` and `test_solution.py` from the request and the
forced signature, sees the whole verification report and fixes either file. There is no
Analyst, no specification, no example tests, no second agent and no disputes: B1 measures
what the fix loop adds over a single call (B0), and the full system (F) what the
independent QA adds on top. It uses the Developer role's model chain, like B0 and the
Developer of F.
"""

from __future__ import annotations

import ast

from pydantic import BaseModel

from devteam.agents.base import MAX_ERROR_CHARS, LLMAgent, load_prompt, parse_code
from devteam.agents.developer import check_source
from devteam.ports import AgentResult
from devteam.schemas import MODULE_NAME, VerifyReport, parse_signature

NODE_WRITE = "solo_write"
NODE_FIX = "solo_fix"


class SoloArtifact(BaseModel):
    code: str  # solution.py
    tests: str  # test_solution.py
    notes: str


def check_tests_source(tests: str, function_name: str) -> list[str]:
    tree, problems = parse_code(tests, "tests")
    if tree is None:
        return problems
    if not any(
        isinstance(n, ast.ImportFrom) and n.module == MODULE_NAME
        and any(a.name == function_name for a in n.names)
        for n in ast.walk(tree)
    ):
        problems.append(f"the tests must contain `from solution import {function_name}`")
    if not any(isinstance(n, ast.FunctionDef) and n.name.startswith("test")
               for n in ast.walk(tree)):
        problems.append("the tests define no test function (`def test_...`)")
    return problems


def render_report(report: VerifyReport) -> str:
    """The failing part of the report, both files (the single agent owns both)."""
    lines = [f"Stage failed: {report.stage_failed or 'none'}"]
    if report.failing_file:
        lines.append(f"File: {report.failing_file}")
    if report.diagnostics:
        lines.append(f"Diagnostics:\n{report.diagnostics[:MAX_ERROR_CHARS]}")
    failing = report.failing_tests()
    if failing:
        lines.append("Failing tests:")
        lines += [f"- {t.name}: {t.outcome}: {t.message or ''}".rstrip() for t in failing]
    return "\n".join(lines)


class SoloDeveloper(LLMAgent):
    role = "developer"

    def node_name(self, fix_mode: bool) -> str:
        return NODE_FIX if fix_mode else NODE_WRITE

    def _check(self, art: SoloArtifact, function_name: str) -> list[str]:
        return [*check_source(art.code, function_name, self.policy),
                *check_tests_source(art.tests, function_name)]

    def write(self, request: str, signature: str) -> AgentResult[SoloArtifact]:
        name = parse_signature(signature).name
        messages = load_prompt("solo_write").messages(
            request=request, signature=signature.strip().removesuffix(":"), function_name=name)
        return self._ask(SoloArtifact, messages, lambda art: self._check(art, name))

    def fix(self, request: str, signature: str, current: SoloArtifact, report: VerifyReport,
            history: str) -> AgentResult[SoloArtifact]:
        name = parse_signature(signature).name
        messages = load_prompt("solo_fix").messages(
            request=request, signature=signature.strip().removesuffix(":"), function_name=name,
            code=current.code, tests=current.tests, report=render_report(report),
            history=history or "(none)")
        return self._ask(SoloArtifact, messages, lambda art: self._check(art, name),
                         fix_mode=True)
