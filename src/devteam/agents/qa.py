"""QA agent: writes and fixes `test_solution.py` from the spec alone (design §4.3).

Independent verification is structural: neither the spec nor `QAFixContext` carries the
solution code, so no message this agent sends can contain it. The only way in is the
`code` argument, which the nodes pass only for the benchmark's F-see configuration
(`workflow.qa_sees_code`, §15.2); it switches to the `*_see` prompts.
"""

from __future__ import annotations

import ast
import json

from devteam.agents.base import MAX_ERROR_CHARS, LLMAgent, load_prompt, parse_code, spec_json
from devteam.ports import AgentResult, QAFixContext
from devteam.schemas import MODULE_NAME, Spec, TestArtifact


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _base_name(test_name: str) -> str:
    """`TestX::test_y[case]` or `TestX.test_y` -> `test_y`."""
    name = test_name.split("[", 1)[0]
    return name.replace("::", ".").rsplit(".", 1)[-1].strip()


def check_tests(art: TestArtifact, spec: Spec, *, require_coverage: bool = True) -> list[str]:
    tree, problems = parse_code(art.code)
    if tree is None:
        return problems
    imports_function = any(
        isinstance(n, ast.ImportFrom)
        and n.module == MODULE_NAME
        and any(a.name == spec.function_name for a in n.names)
        for n in ast.walk(tree)
    )
    if not imports_function:
        problems.append(f"the tests must contain `from solution import {spec.function_name}`")

    if not require_coverage and not art.coverage_map:
        return problems
    defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    covered = {_norm(k) for k, names in art.coverage_map.items() if names}
    missing = [e.description for e in spec.edge_cases if _norm(e.description) not in covered]
    if missing:
        problems.append(
            "`coverage_map` must map every edge case (its description, verbatim) to at "
            f"least one test; missing: {json.dumps(missing, ensure_ascii=False)}"
        )
    unknown = sorted(
        {n for names in art.coverage_map.values() for n in names if _base_name(n) not in defined}
    )
    if unknown:
        problems.append(f"`coverage_map` names tests that do not exist: {unknown}")
    return problems


def check_fix(art: TestArtifact, ctx: QAFixContext) -> list[str]:
    problems = check_tests(art, ctx.spec, require_coverage=False)
    answered = {r.test_name for r in art.dispute_resolutions}
    unanswered = [d.test_name for d in ctx.disputes if d.test_name not in answered]
    if unanswered:
        problems.append(
            f"`dispute_resolutions` must answer every dispute; unanswered: {unanswered}"
        )
    return problems


def render_report(ctx: QAFixContext) -> str:
    """The report is already filtered to test_solution.py by the node (§4.3)."""
    report = ctx.report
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


def render_disputes(ctx: QAFixContext) -> str:
    if not ctx.disputes:
        return "(none)"
    return json.dumps([d.model_dump() for d in ctx.disputes], ensure_ascii=False, indent=2)


class QA(LLMAgent):
    role = "qa"

    def write(self, spec: Spec, *, code: str | None = None) -> AgentResult[TestArtifact]:
        """`code` (F-see only, §15.2) switches to the prompt that shows the solution."""
        values = {"spec": spec_json(spec), "function_name": spec.function_name}
        if code is None:
            messages = load_prompt("qa_write").messages(**values)
        else:
            messages = load_prompt("qa_write_see").messages(**values, code=code)
        return self._ask(TestArtifact, messages, lambda art: check_tests(art, spec))

    def fix(self, ctx: QAFixContext, *, code: str | None = None) -> AgentResult[TestArtifact]:
        values = {
            "spec": spec_json(ctx.spec),
            "function_name": ctx.spec.function_name,
            "tests": ctx.tests,
            "report": render_report(ctx),
            "disputes": render_disputes(ctx),
        }
        if code is None:
            messages = load_prompt("qa_fix").messages(**values)
        else:
            messages = load_prompt("qa_fix_see").messages(**values, code=code)
        return self._ask(TestArtifact, messages, lambda art: check_fix(art, ctx), fix_mode=True)
