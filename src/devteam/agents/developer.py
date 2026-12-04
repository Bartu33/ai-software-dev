"""Developer agent: writes and fixes `solution.py` (design §4.2, §9.9).

What the two modes see follows the table in §4.2 exactly:

- `write`: the spec only (never the tests);
- `fix`: only what is in `DeveloperFixContext`: the spec, its latest code, the failing
  part of the report, the source of the failing tests and short round summaries.
"""

from __future__ import annotations

import ast

from devteam.agents.base import MAX_ERROR_CHARS, LLMAgent, load_prompt, parse_code, spec_json
from devteam.policy import import_problem
from devteam.ports import AgentResult, DeveloperFixContext
from devteam.schemas import CodeArtifact, Spec
from devteam.settings import PolicySettings
from devteam.state import RoundSummary

FORBIDDEN_NAMES = frozenset({"print", "input"})


def check_code(code: str, spec: Spec, policy: PolicySettings | None = None) -> list[str]:
    """Deterministic checks of `solution.py`; any problem triggers the repair call.

    Imports follow the sandbox's rule (`devteam.policy`): any standard library module
    that is not banned. `spec.allowed_imports` guides the prompt but is not a hard limit,
    so code the sandbox would accept is never sent back for repair.
    """
    return check_source(code, spec.function_name, policy)


def check_source(code: str, function_name: str,
                 policy: PolicySettings | None = None) -> list[str]:
    """`check_code` without a spec: only the name of the function is needed."""
    policy = policy or PolicySettings()
    tree, problems = parse_code(code)
    if tree is None:
        return problems
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            problems.append(f"`{node.id}` is not allowed (line {node.lineno})")
        elif isinstance(node, ast.Import):
            problems += [
                f"import of `{a.name}` is not allowed (line {node.lineno}): {why}"
                for a in node.names
                if (why := import_problem(a.name, policy)) is not None
            ]
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module is None:
                problems.append(f"relative imports are not allowed (line {node.lineno})")
            elif (why := import_problem(node.module, policy)) is not None:
                problems.append(
                    f"import from `{node.module}` is not allowed (line {node.lineno}): {why}"
                )
    if not any(
        isinstance(n, ast.FunctionDef) and n.name == function_name for n in tree.body
    ):
        problems.append(f"`solution.py` must define `def {function_name}(...)` at top level")
    return problems


def check_artifact(
    art: CodeArtifact, spec: Spec, *, fix_mode: bool, policy: PolicySettings | None = None
) -> list[str]:
    problems = check_code(art.code, spec, policy)
    if not fix_mode and art.disputes:
        problems.append("`disputes` must be empty when writing the first draft")
    return problems


def _round_line(r: RoundSummary) -> str:
    stage = r["stage_failed"] or "all stages passed"
    failing = ", ".join(r["failing"]) or "none"
    return (
        f"- attempt {r['attempt']}: {stage}; passed {r['passed']}, failed {r['failed']}; "
        f"failing: {failing}"
    )


def render_report(ctx: DeveloperFixContext) -> str:
    """The failing part of the report; passing tests are left out (§4.2)."""
    report = ctx.report
    lines = [f"Stage failed: {report.stage_failed or 'none'}"]
    if report.failing_file:
        lines.append(f"File: {report.failing_file}")
    if report.diagnostics:
        lines.append(f"Diagnostics:\n{report.diagnostics[:MAX_ERROR_CHARS]}")
    failing = report.failing_tests()
    if failing:
        lines.append("Failing tests:")
        lines += [f"- {t.key}: {t.outcome}: {t.message or ''}".rstrip() for t in failing]
    return "\n".join(lines)


def render_failing_sources(ctx: DeveloperFixContext) -> str:
    if not ctx.failing_test_sources:
        return "(none)"
    return "\n\n".join(
        f"# {key}\n{source.rstrip()}" for key, source in ctx.failing_test_sources.items()
    )


def examples_rule(trusted: bool) -> str:
    if trusted:
        return (
            "The user approved the specification, so tests in test_examples.py are correct "
            "by definition. Do not dispute them."
        )
    return (
        "The user did not approve the specification, so a test in test_examples.py may be "
        "disputed like any other test."
    )


class Developer(LLMAgent):
    role = "developer"

    def write(self, spec: Spec) -> AgentResult[CodeArtifact]:
        messages = load_prompt("developer_write").messages(
            spec=spec_json(spec), function_name=spec.function_name
        )
        return self._ask(
            CodeArtifact,
            messages,
            lambda art: check_artifact(art, spec, fix_mode=False, policy=self.policy),
        )

    def fix(self, ctx: DeveloperFixContext) -> AgentResult[CodeArtifact]:
        # Models without a temperature (Claude) get variety from the previous round's
        # summary and the "do not repeat the approach" rule; every model gets them (§9.9).
        history = "\n".join(_round_line(r) for r in ctx.history) or "(none)"
        messages = load_prompt("developer_fix").messages(
            spec=spec_json(ctx.spec),
            function_name=ctx.spec.function_name,
            code=ctx.code,
            report=render_report(ctx),
            failing_tests=render_failing_sources(ctx),
            history=history,
            hint=ctx.hint or "(none)",
            examples_rule=examples_rule(ctx.examples_trusted),
        )
        return self._ask(
            CodeArtifact,
            messages,
            lambda art: check_artifact(art, ctx.spec, fix_mode=True, policy=self.policy),
            fix_mode=True,
        )
