"""Aborted runs: budget, no model, invalid output -> status "aborted", no crash (§9.6, §9.8).

Also one run end to end with the real agents on fake chat models.
"""

from __future__ import annotations

from typing import Any

import pytest

from devteam.agents.base import AgentOutputError
from devteam.graph import build_graph, initial_state, run_config
from devteam.llm.factory import AllModelsFailed, Attempt
from devteam.llm.usage import BudgetExceeded
from devteam.ports import AgentResult, Deps, DeveloperFixContext, QAFixContext
from devteam.schemas import TESTS_FILE, CodeArtifact, Spec
from devteam.settings import Settings
from devteam.state import Usage
from devteam.testing.fakes import (
    SOLUTION_V1,
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    make_report,
    sample_spec,
    sample_test_artifact,
)
from tests.agent_fakes import Team, agent_settings, bad, ok

SPEC = sample_spec()
USAGE = Usage(node="developer", model="deepseek:dev-model", input_tokens=900, output_tokens=200,
              latency_s=1.0)


def budget_error() -> BudgetExceeded:
    exc = BudgetExceeded(61_000, 60_000)
    exc.usage.append(USAGE)
    return exc


def models_error(role: str = "qa") -> AllModelsFailed:
    return AllModelsFailed(role, [Attempt("groq:m", "failed", "HTTPError: Error code: 503")])  # type: ignore[arg-type]


def output_error(role: str = "developer") -> AgentOutputError:
    return AgentOutputError(role, "- `print` is not allowed (line 3)", [USAGE, USAGE])  # type: ignore[arg-type]


class Raising:
    """Agent that raises `exc` on `on` calls ("all", "write", "fix", ...) and passes the
    other calls to `inner`."""

    def __init__(self, exc: Exception, inner: Any = None, *, on: str = "all") -> None:
        self.exc, self.inner, self.on = exc, inner, on
        self.calls = 0

    def _maybe(self, method: str, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self.on in ("all", method):
            raise self.exc
        return getattr(self.inner, method)(*args, **kwargs)

    def analyze(self, request: str, **kwargs: Any) -> AgentResult[Spec]:
        return self._maybe("analyze", request, **kwargs)  # type: ignore[no-any-return]

    def write(self, spec: Spec) -> Any:
        return self._maybe("write", spec)

    def fix(self, ctx: DeveloperFixContext | QAFixContext) -> Any:
        return self._maybe("fix", ctx)


def run(
    *,
    analyst: Any = None,
    developer: Any = None,
    qa: Any = None,
    reports: list[Any] | None = None,
) -> tuple[dict[str, Any], ScriptedSandbox]:
    settings = Settings()
    sandbox = ScriptedSandbox(reports or [])
    deps = Deps(
        analyst or ScriptedAnalyst([SPEC]),
        developer or ScriptedDeveloper(CodeArtifact(code=SOLUTION_V1, notes="v1")),
        qa or ScriptedQA(sample_test_artifact(SPEC)),
        sandbox,
        settings,
    )
    state = initial_state("top 5 words", settings=settings, mode="auto")
    out = build_graph(deps).invoke(state, run_config(state["run_id"], settings))
    return dict(out), sandbox


def _nodes(out: dict[str, Any]) -> list[str]:
    return [e["node"] for e in out["events"]]


@pytest.mark.parametrize(
    ("branch", "exc", "reason"),
    [
        ("developer", budget_error(), "budget_exceeded"),
        ("qa", models_error(), "all_models_failed"),
        ("developer", output_error(), "invalid_agent_output"),
    ],
)
def test_abort_in_a_parallel_branch_skips_verify(
    branch: str, exc: Exception, reason: str
) -> None:
    out, sandbox = run(**{branch: Raising(exc)})
    assert (out["status"], out["outcome_reason"]) == ("aborted", reason)
    assert sandbox.calls == []  # verify never ran the sandbox
    assert "verify" not in _nodes(out)
    last = out["events"][-1]
    assert (last["node"], last["kind"]) == ("finalize", "error")
    assert "run aborted" in last["message"] and str(exc) in last["message"]
    assert out["final"]["label"] == "not verified"


def test_budget_abort_keeps_the_usage_of_the_failed_call() -> None:
    out, _ = run(developer=Raising(budget_error()))
    assert USAGE in out["usage"]
    assert "Token budget for the run was exceeded" in out["events"][-1]["message"]


def test_both_parallel_branches_aborting_does_not_crash() -> None:
    out, sandbox = run(developer=Raising(budget_error()), qa=Raising(models_error()))
    assert out["status"] == "aborted"
    assert {a["node"] for a in out["aborts"]} == {"developer_write", "qa_write"}
    assert sandbox.calls == []


def test_analyst_abort_goes_straight_to_finalize() -> None:
    out, sandbox = run(analyst=Raising(models_error("analyst")))
    assert (out["status"], out["outcome_reason"]) == ("aborted", "all_models_failed")
    assert _nodes(out) == ["analyst", "finalize"]
    assert sandbox.calls == []


def test_abort_in_a_fix_round_returns_the_best_attempt() -> None:
    developer = Raising(output_error(), ScriptedDeveloper(CodeArtifact(code=SOLUTION_V1,
                                                                        notes="v1")), on="fix")
    out, sandbox = run(developer=developer,
                       reports=[make_report(failing=[(TESTS_FILE, "test_case_1")])])
    assert (out["status"], out["outcome_reason"]) == ("aborted", "invalid_agent_output")
    assert len(sandbox.calls) == 1  # verified once, then the fix aborted
    assert out["final"]["code"] == SOLUTION_V1
    assert out["final"]["label"] == "examples ✓, 4/5 tests passed"
    assert _nodes(out)[-2:] == ["developer_fix", "finalize"]


def test_qa_fix_abort_does_not_verify_again() -> None:
    qa = Raising(budget_error(), ScriptedQA(sample_test_artifact(SPEC)), on="fix")
    out, sandbox = run(qa=qa, reports=[make_report(stage="lint", failing_file=TESTS_FILE)])
    assert (out["status"], out["outcome_reason"]) == ("aborted", "budget_exceeded")
    assert len(sandbox.calls) == 1


# --- the real agents on fake models -------------------------------------------------------


def _real_run(team: Team, reports: list[Any]) -> tuple[dict[str, Any], ScriptedSandbox]:
    sandbox = ScriptedSandbox(reports)
    deps = Deps(team.analyst, team.developer, team.qa, sandbox, team.settings)
    state = initial_state("top 5 words", settings=team.settings, mode="auto")
    out = build_graph(deps).invoke(state, run_config(state["run_id"], team.settings))
    return dict(out), sandbox


def test_real_agents_run_end_to_end_on_fake_models() -> None:
    team = Team(analyst=[ok(SPEC)],
                developer=[ok(CodeArtifact(code=SOLUTION_V1, notes="v1"))],
                qa=[bad(), ok(sample_test_artifact(SPEC))])
    out, sandbox = _real_run(team, [make_report()])
    assert (out["status"], out["outcome_reason"]) == ("passed", "all_passed")
    assert sandbox.calls[0]["solution.py"] == SOLUTION_V1
    # every call is in the state, the QA repair included
    assert [u["node"] for u in out["usage"]].count("qa") == 2
    assert sum(u["input_tokens"] + u["output_tokens"] for u in out["usage"]) == 600
    # the parallel branches shared the run's context
    ctx = next(iter(team.runs._runs.values()))
    assert ctx.usage.total_tokens == 600
    assert ctx.families("developer") == {"d-family"} and ctx.families("qa") == {"q-family"}


def test_real_agents_budget_overrun_aborts_without_verify() -> None:
    team = Team(agent_settings(token_budget_per_run=400),
                analyst=[ok(SPEC, tokens=(200, 100))],
                developer=[ok(CodeArtifact(code=SOLUTION_V1, notes="v1"), tokens=(100, 50))],
                qa=[ok(sample_test_artifact(SPEC), tokens=(100, 50))])
    out, sandbox = _real_run(team, [])
    assert (out["status"], out["outcome_reason"]) == ("aborted", "budget_exceeded")
    assert sandbox.calls == []


def test_real_agents_failed_repair_aborts() -> None:
    team = Team(analyst=[ok(SPEC)], developer=[bad(), bad()],
                qa=[ok(sample_test_artifact(SPEC))])
    out, sandbox = _real_run(team, [])
    assert (out["status"], out["outcome_reason"]) == ("aborted", "invalid_agent_output")
    assert sandbox.calls == []


def test_real_agents_all_models_failed_aborts() -> None:
    team = Team(analyst=[RuntimeError("provider down")])
    out, _ = _real_run(team, [])
    assert (out["status"], out["outcome_reason"]) == ("aborted", "all_models_failed")
    assert "provider down" in out["events"][-1]["message"]


def test_scripted_fakes_need_no_run_scope_changes() -> None:
    # The Phase 2 fakes ignore the run scope; their usage list stays empty.
    out, _ = run(reports=[make_report()])
    assert out["status"] == "passed" and out["usage"] == [] and out["aborts"] == []

