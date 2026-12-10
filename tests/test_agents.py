"""LLM agents on fake chat models: prompts, checks and the single repair call (§4, §9.8)."""

from __future__ import annotations

import json

import pytest

from devteam.agents.analyst import check_spec, same_signature
from devteam.agents.base import AgentOutputError, load_prompt
from devteam.agents.developer import check_code
from devteam.agents.qa import check_tests
from devteam.llm import runs
from devteam.llm.factory import AllModelsFailed
from devteam.llm.runs import run_scope
from devteam.llm.usage import BudgetExceeded
from devteam.ports import DeveloperFixContext, QAFixContext
from devteam.schemas import (
    EXAMPLES_FILE,
    TESTS_FILE,
    CodeArtifact,
    Dispute,
    DisputeResolution,
    Example,
)
from devteam.settings import PolicySettings, Settings
from devteam.state import RoundSummary
from devteam.testing.fakes import (
    SOLUTION_V1,
    SOLUTION_V2,
    make_report,
    sample_spec,
    sample_test_artifact,
    sample_tests,
)
from tests.agent_fakes import FakeModel, Team, agent_settings, bad, ok

SPEC = sample_spec()
TESTS = sample_test_artifact(SPEC)
CODE = CodeArtifact(code=SOLUTION_V1, notes="first draft")


@pytest.fixture(autouse=True)
def scope() -> object:
    with run_scope("run-1") as s:
        yield s


def _analyze(team: Team, **kwargs: object) -> object:
    args: dict[str, object] = {"feedback": None, "previous": None, "forced_signature": None}
    args.update(kwargs)
    return team.analyst.analyze("top 5 words", **args)  # type: ignore[arg-type]


# --- prompts ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["analyst", "developer_write", "developer_fix", "qa_write", "qa_fix",
             "baseline_write", "solo_write", "solo_fix"]
)
def test_every_prompt_loads_as_package_data(name: str) -> None:
    prompt = load_prompt(name)
    assert prompt.system.template and prompt.user.template
    assert "<!-- user -->" not in prompt.system.template + prompt.user.template


def test_agent_outside_a_run_scope_is_an_error() -> None:
    team = Team(developer=[ok(CODE)])
    token = runs._current.set(None)  # leave the fixture's scope
    try:
        with pytest.raises(RuntimeError, match="outside a run scope"):
            team.developer.write(SPEC)
    finally:
        runs._current.reset(token)


# --- shared flow: happy path, repair, failed repair -------------------------------------


def test_happy_path_returns_the_output_and_its_usage() -> None:
    team = Team(analyst=[ok(SPEC, tokens=(300, 200))])
    result = _analyze(team)
    assert result.output == SPEC  # type: ignore[attr-defined]
    assert result.usage == [  # type: ignore[attr-defined]
        {"node": "analyst", "model": "groq:analyst-model", "input_tokens": 300,
         "output_tokens": 200, "latency_s": pytest.approx(0, abs=1)}
    ]
    assert len(team.model("analyst").inputs) == 1


@pytest.mark.parametrize("role", ["analyst", "developer", "qa"])
def test_parsing_error_gets_one_repair_call(role: str) -> None:
    good = {"analyst": SPEC, "developer": CODE, "qa": TESTS}[role]
    team = Team(**{role: [bad("{broken answer"), ok(good)]})
    if role == "analyst":
        result = _analyze(team)
    elif role == "developer":
        result = team.developer.write(SPEC)
    else:
        result = team.qa.write(SPEC)

    assert result.output == good  # type: ignore[attr-defined]
    assert len(result.usage) == 2  # type: ignore[attr-defined]  # the repair is counted
    first, repair = team.model(role).inputs
    assert repair[: len(first)] == first
    text = str(repair[-1].content)
    assert "EOF while parsing" in text  # the error ...
    assert "{broken answer" in text  # ... and the previous answer


@pytest.mark.parametrize("role", ["analyst", "developer", "qa"])
def test_failed_repair_raises_agent_output_error(role: str) -> None:
    team = Team(**{role: [bad(), bad(error="still broken")]})
    with pytest.raises(AgentOutputError, match="still broken") as info:
        if role == "analyst":
            _analyze(team)
        elif role == "developer":
            team.developer.write(SPEC)
        else:
            team.qa.write(SPEC)
    assert len(info.value.usage) == 2
    assert len(team.model(role).inputs) == 2  # no loop: exactly one repair


# --- next model after a failed repair (§9.8) --------------------------------------------

BACKUP = "groq:dev-backup"


def two_developer_models(dev_family: str = "d-family", qa_family: str = "q-family") -> Settings:
    def entry(key: str, family: str) -> dict[str, object]:
        provider, model = key.split(":", 1)
        return {"provider": provider, "model": model, "family": family, "max_tokens": 500,
                "temperature": 0.2}

    return Settings.model_validate({"models": {
        "analyst": [entry("groq:analyst-model", "a-family")],
        "developer": [entry("deepseek:dev-model", dev_family), entry(BACKUP, "b-family")],
        "qa": [entry("nvidia:qa-model", qa_family)],
    }})


def team_with_backup(settings: Settings, developer: list[object],
                     backup: list[object]) -> tuple[Team, FakeModel]:
    team = Team(settings, developer=developer)
    team.models[BACKUP] = FakeModel(backup)
    return team, team.models[BACKUP]


def test_invalid_answer_after_the_repair_moves_to_the_next_model() -> None:
    team, backup = team_with_backup(two_developer_models(), [bad(), bad()], [ok(CODE)])
    result = team.developer.write(SPEC)
    assert result.output == CODE
    assert [u["model"] for u in result.usage] == [
        "deepseek:dev-model", "deepseek:dev-model", BACKUP]
    # The next model starts again from the original messages, without the rejected answers.
    assert backup.inputs == [team.model("developer").inputs[0]]


def test_every_model_invalid_raises_agent_output_error() -> None:
    team, backup = team_with_backup(two_developer_models(), [bad(), bad()],
                                    [bad(), bad(error="still broken")])
    with pytest.raises(AgentOutputError, match="still broken") as info:
        team.developer.write(SPEC)
    assert len(info.value.usage) == 4
    assert len(team.model("developer").inputs) == 2 and len(backup.inputs) == 2


def test_a_dropped_models_family_is_free_for_the_partner() -> None:
    settings = two_developer_models(dev_family="shared", qa_family="shared")
    team, _ = team_with_backup(settings, [bad(), bad()], [ok(CODE)])
    team.models["nvidia:qa-model"].script = [ok(TESTS)]
    team.developer.write(SPEC)
    assert team.qa.write(SPEC).output == TESTS  # "shared" produced nothing the run keeps


def test_a_family_used_earlier_in_the_run_stays_taken() -> None:
    settings = two_developer_models(dev_family="shared", qa_family="shared")
    team, _ = team_with_backup(settings, [ok(CODE), bad(), bad()], [ok(CODE)])
    team.models["nvidia:qa-model"].script = [ok(TESTS)]  # would answer if it were allowed
    team.developer.write(SPEC)  # the first draft came from "shared"
    team.developer.write(SPEC)  # this one falls back to the backup
    with pytest.raises(AllModelsFailed, match="used by developer"):
        team.qa.write(SPEC)
    assert team.models["nvidia:qa-model"].inputs == []


def test_pydantic_validation_error_triggers_repair() -> None:
    # The structured parser may hand back a dict; it is validated against the schema too.
    broken = SPEC.model_dump()
    broken["examples"] = broken["examples"][:1]  # at least 3 are required
    team = Team(analyst=[{"raw": None, "parsed": broken, "parsing_error": None}, ok(SPEC)])
    assert _analyze(team).output == SPEC  # type: ignore[attr-defined]
    assert "at least 3" in str(team.model("analyst").inputs[1][-1].content)


def test_budget_and_model_errors_keep_the_usage_of_earlier_calls() -> None:
    team = Team(agent_settings(token_budget_per_run=200),
                developer=[ok(CodeArtifact(code="def f(:", notes="x"), tokens=(150, 100))])
    with pytest.raises(BudgetExceeded) as budget:
        team.developer.write(SPEC)
    assert [u["input_tokens"] for u in budget.value.usage] == [150]

    team = Team(developer=[ok(CodeArtifact(code="def f(:", notes="x")), RuntimeError("down")])
    with pytest.raises(AllModelsFailed) as failed:
        team.developer.write(SPEC)
    assert len(failed.value.usage) == 1


# --- Analyst ----------------------------------------------------------------------------


def test_forced_signature_mismatch_triggers_repair() -> None:
    forced = "def top_words(text: str, k: int = 3) -> list[tuple[str, int]]"
    assert check_spec(SPEC, forced)
    assert same_signature(SPEC.signature + ":", SPEC.signature.replace(", ", ",  "))

    fixed = sample_spec(signature=forced)
    team = Team(analyst=[ok(SPEC), ok(fixed)])
    assert _analyze(team, forced_signature=forced).output == fixed  # type: ignore[attr-defined]
    first, repair = team.model("analyst").inputs
    assert forced in str(first[-1].content)
    assert "must be exactly" in str(repair[-1].content)


def test_revision_mode_sends_the_previous_spec_and_the_feedback() -> None:
    team = Team(analyst=[ok(SPEC)])
    _analyze(team, feedback="k should default to 3", previous=SPEC)
    user = str(team.model("analyst").inputs[0][-1].content)
    assert "k should default to 3" in user
    assert SPEC.signature in user and "top 5 words" in user


def test_analyst_prompt_asks_for_the_users_language() -> None:
    prompt = load_prompt("analyst").system.template
    assert "same language as the request" in prompt
    # A concrete language as the example made a model answer an English request in it.
    assert "Turkish" not in prompt


def test_analyst_prompt_examples_are_valid_example_objects() -> None:
    # Models sent `expected` as a JSON number (`0`) instead of a string with Python source,
    # which fails the `Spec` schema; the prompt shows the exact form, so it must be valid.
    prompt = load_prompt("analyst").system.template
    written = [line.strip().strip("`") for line in prompt.splitlines()
               if line.strip().startswith('`{"call"')]
    assert len(written) == 2
    examples = [Example.model_validate(json.loads(line)) for line in written]
    assert examples[0].expected == "[('a', 2)]" and examples[0].raises is None
    assert examples[1].raises == "ValueError" and examples[1].expected is None
    assert "Never answer with" in prompt and "the schema" in prompt


# --- Developer --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "problem"),
    [
        ("import os\n\ndef top_words(text: str, k: int = 5) -> list[tuple[str, int]]:\n"
         "    return []\n", "import of `os` is not allowed"),
        ("from numpy import array\n\ndef top_words(text: str, k: int = 5) -> "
         "list[tuple[str, int]]:\n    return []\n", "not in the standard library"),
        ("import os.path\n\ndef top_words(text: str, k: int = 5) -> list[tuple[str, int]]:\n"
         "    return []\n", "module `os` is banned"),
        ("def top_words(text: str, k: int = 5) -> list[tuple[str, int]]:\n"
         "    print(text)\n    return []\n", "`print` is not allowed"),
        ("def top_words(text: str, k: int = 5) -> list[tuple[str, int]]:\n"
         "    return input()\n", "`input` is not allowed"),
        ("def top_words(text: str, k: int = 5) -> list[tuple[str, int]]\n", "not valid Python"),
        ("def other() -> None:\n    pass\n", "must define `def top_words"),
        ("from . import x\n\ndef top_words(text: str, k: int = 5) -> list[tuple[str, int]]:\n"
         "    return []\n", "relative imports"),
    ],
)
def test_code_check_catches(code: str, problem: str) -> None:
    assert any(problem in p for p in check_code(code, SPEC))


def test_code_check_accepts_allowed_imports_and_typing() -> None:
    code = "from __future__ import annotations\nfrom typing import Final\n" + SOLUTION_V1
    assert check_code(code, SPEC) == []
    assert check_code("import collections.abc\n" + SOLUTION_V1, SPEC) == []


def test_code_check_follows_the_sandbox_rule_not_the_spec_list() -> None:
    # `re` is not in SPEC.allowed_imports, but the sandbox accepts any non-banned stdlib
    # module, so the agent must not send this code back for repair.
    assert "re" not in SPEC.allowed_imports
    assert check_code("import re\n" + SOLUTION_V1, SPEC) == []
    # An extra module allowed by the policy is accepted too.
    policy = PolicySettings(allowed_imports=["numpy"])
    assert check_code("import numpy\n" + SOLUTION_V1, SPEC, policy) == []


def test_spec_with_a_banned_or_unknown_module_triggers_repair() -> None:
    bad = sample_spec(allowed_imports=["collections", "os", "requests"])
    problems = check_spec(bad, None)
    assert len(problems) == 2
    assert "`os`" in problems[0] and "banned" in problems[0]
    assert "`requests`" in problems[1] and "standard library" in problems[1]
    assert check_spec(SPEC, None) == []


def test_import_violation_triggers_repair() -> None:
    sneaky = CodeArtifact(code="import subprocess\n" + SOLUTION_V1, notes="x")
    team = Team(developer=[ok(sneaky), ok(CODE)])
    assert team.developer.write(SPEC).output == CODE
    assert "import of `subprocess` is not allowed" in str(
        team.model("developer").inputs[1][-1].content
    )


def test_write_mode_sees_the_spec_but_no_tests() -> None:
    team = Team(developer=[ok(CODE)])
    team.developer.write(SPEC)
    text = "\n".join(team.model("developer").texts())
    assert SPEC.signature in text and "ties broken alphabetically" in text
    assert "def test_" not in text and "from solution import" not in text
    assert team.model("developer").build_kwargs[0]["temperature"] == 0.2


def _fix_ctx(*, trusted: bool = False) -> DeveloperFixContext:
    report = make_report(failing=[(TESTS_FILE, "test_case_2"), (EXAMPLES_FILE, "test_example_1")])
    history = [RoundSummary(attempt=0, stage_failed="tests", failing=["test_solution.py::"
                            "test_case_2"], fingerprint="abc", disputed=False, passed=6, failed=2)]
    return DeveloperFixContext(
        spec=SPEC,
        code=SOLUTION_V1,
        report=report,
        failing_test_sources={f"{TESTS_FILE}::test_case_2": "def test_case_2() -> None:\n"
                              "    assert top_words('b a', 2) == [('a', 1), ('b', 1)]"},
        history=history,
        hint=None,
        examples_trusted=trusted,
    )


def test_fix_mode_sees_only_the_context() -> None:
    team = Team(developer=[ok(CodeArtifact(code=SOLUTION_V2, notes="sorted ties"))])
    result = team.developer.fix(_fix_ctx())
    assert result.output.code == SOLUTION_V2
    user = str(team.model("developer").inputs[0][-1].content)
    assert SOLUTION_V1 in user  # its own latest code
    assert "assert top_words('b a', 2)" in user  # the failing test's source
    assert "test_solution.py::test_case_2: failed" in user
    assert "attempt 0: tests" in user  # short round summary
    # Passing tests are not shown, neither by name nor by source.
    assert "test_case_1" not in user and "test_example_2" not in user
    assert "may be disputed" in str(team.model("developer").inputs[0][0].content)
    assert team.model("developer").build_kwargs[0]["temperature"] == 0.4  # fix_temperature


def test_fix_prompt_tells_every_model_not_to_repeat_itself() -> None:
    # §9.9: models without a temperature (Claude) need it; every model gets it.
    system = load_prompt("developer_fix").system.template
    assert "do not repeat that approach" in system
    assert "Do not break tests that currently pass" in system


def test_fix_with_trusted_examples_forbids_disputing_them() -> None:
    team = Team(developer=[ok(CODE)])
    team.developer.fix(_fix_ctx(trusted=True))
    assert "Do not dispute them" in str(team.model("developer").inputs[0][0].content)


def test_disputes_in_the_first_draft_trigger_repair() -> None:
    dispute = Dispute(test_file=TESTS_FILE, test_name="test_x", reason="r", spec_quote="q")
    team = Team(developer=[ok(CodeArtifact(code=SOLUTION_V1, notes="x", disputes=[dispute])),
                           ok(CODE)])
    assert team.developer.write(SPEC).output == CODE


# --- QA ---------------------------------------------------------------------------------


def test_missing_edge_case_in_coverage_map_triggers_repair() -> None:
    partial = TESTS.model_copy(update={"coverage_map": {"empty text": ["test_case_1"]}})
    problems = check_tests(partial, SPEC)
    assert any("negative k" in p and "equal counts" in p for p in problems)

    team = Team(qa=[ok(partial), ok(TESTS)])
    assert team.qa.write(SPEC).output == TESTS
    assert "missing" in str(team.model("qa").inputs[1][-1].content)


def test_tests_must_import_the_function_and_name_real_tests() -> None:
    plain_import = (
        "import solution\n\n\ndef test_case_1() -> None:\n"
        "    assert solution.top_words('', 1) == []\n"
    )
    wrong_import = TESTS.model_copy(update={"code": plain_import})
    assert any("from solution import top_words" in p for p in check_tests(wrong_import, SPEC))
    ghost = TESTS.model_copy(update={"coverage_map": {**TESTS.coverage_map,
                                                      "empty text": ["test_ghost"]}})
    assert any("test_ghost" in p for p in check_tests(ghost, SPEC))
    broken = TESTS.model_copy(update={"code": "def test_(:\n"})
    assert any("not valid Python" in p for p in check_tests(broken, SPEC))
    # Parametrized ids and class methods map to the function name.
    named = TESTS.model_copy(update={"coverage_map": {
        e.description: ["test_case_1[a-1]", "TestX::test_case_2"] for e in SPEC.edge_cases}})
    assert check_tests(named, SPEC) == []


def _qa_ctx(*disputes: Dispute) -> QAFixContext:
    return QAFixContext(spec=SPEC, tests=TESTS.code,
                        report=make_report(failing=[(TESTS_FILE, "test_case_3")]),
                        disputes=list(disputes))


def test_qa_fix_must_answer_every_dispute() -> None:
    dispute = Dispute(test_file=TESTS_FILE, test_name="test_case_3", reason="contradicts",
                      spec_quote="ties broken alphabetically")
    silent = TESTS.model_copy(update={"coverage_map": {}})
    answered = silent.model_copy(update={"dispute_resolutions": [
        DisputeResolution(test_name="test_case_3", accepted=False, reason="spec says so")]})
    team = Team(qa=[ok(silent), ok(answered)])
    assert team.qa.fix(_qa_ctx(dispute)).output == answered
    assert "unanswered: ['test_case_3']" in str(team.model("qa").inputs[1][-1].content)


def test_qa_never_sends_solution_code() -> None:
    dispute = Dispute(test_file=TESTS_FILE, test_name="test_case_3", reason="contradicts",
                      spec_quote="ties broken alphabetically")
    # write, then fix with a dispute, each with a repair round: every message QA sends
    # must be free of the solution code.
    fixed = sample_test_artifact(SPEC, variant="# fixed").model_copy(update={
        "dispute_resolutions": [DisputeResolution(test_name="test_case_3", accepted=True,
                                                  reason="ok")]})
    team = Team(qa=[bad(), ok(TESTS), ok(TESTS), ok(fixed)])
    team.qa.write(SPEC)
    team.qa.fix(_qa_ctx(dispute))
    sent = "\n".join(team.model("qa").texts())
    assert len(team.model("qa").inputs) == 4
    assert SOLUTION_V1 not in sent and SOLUTION_V2 not in sent
    assert "Counter(" not in sent
    assert sample_tests() in sent  # its own tests are there


def test_same_run_scope_shares_one_context() -> None:
    team = Team(developer=[ok(CODE)], qa=[ok(TESTS)])
    team.developer.write(SPEC)
    team.qa.write(SPEC)
    assert team.runs.current().usage.total_tokens == 300
    with run_scope("run-2"):
        assert team.runs.current().usage.total_tokens == 0


def test_agent_policy_matches_the_sandbox_runner() -> None:
    # runner.py must stay standard-library only, so it keeps its own copy of the rule.
    from devteam.execution import runner

    assert set(runner.DEFAULT_BANNED) == set(PolicySettings().banned_modules)


# --- F-see (benchmark configuration, §15.2) ----------------------------------------------


def test_qa_sees_the_code_only_when_it_is_passed() -> None:
    dispute = Dispute(test_file=TESTS_FILE, test_name="test_case_3", reason="contradicts",
                      spec_quote="ties broken alphabetically")
    fixed = sample_test_artifact(SPEC, variant="# fixed").model_copy(update={
        "dispute_resolutions": [DisputeResolution(test_name="test_case_3", accepted=True,
                                                  reason="ok")]})
    team = Team(qa=[ok(TESTS), ok(fixed)])
    team.qa.write(SPEC, code=SOLUTION_V2)
    team.qa.fix(_qa_ctx(dispute), code=SOLUTION_V1)
    first, second = team.model("qa").inputs
    assert SOLUTION_V2 in str(first[-1].content)
    assert "has written from the same specification" in str(first[0].content)
    assert SOLUTION_V1 in str(second[-1].content)
    assert "current solution code" in str(second[0].content)


def test_see_prompts_differ_from_f_only_by_showing_the_code() -> None:
    def rules(text: str) -> str:
        return text.split("Rules:", 1)[1]

    for name in ("qa_write", "qa_fix"):
        f, see = load_prompt(name), load_prompt(f"{name}_see")
        assert rules(f.system.template) == rules(see.system.template)
        assert "$code" in see.user.template and "$code" not in f.user.template
        assert "never see" in f.system.template and "never see" not in see.system.template
