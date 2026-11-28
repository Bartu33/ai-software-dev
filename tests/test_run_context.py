"""Family rule per run (§9.4) and finding a run's context (`llm/runs.py`)."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from devteam.llm.factory import AllModelsFailed, ModelFactory, RunContext
from devteam.llm.runs import RunRegistry, RunScope
from devteam.settings import ApiKeys, Settings
from devteam.state import Usage
from tests.test_llm_factory import FakeChat, FakeClock, FakeInit, HTTPError, keys, ms, reply

SETTINGS = Settings.model_validate(
    {
        "models": {
            "developer": [ms("deepseek", "flash", "deepseek"), ms("nvidia", "nemo", "nemotron")],
            "qa": [ms("deepseek", "flash", "deepseek"), ms("nvidia", "nemo", "nemotron"),
                   ms("groq", "qwen", "qwen")],
        }
    }
)


def _factory(models: dict[str, Any], api_keys: ApiKeys | None = None) -> ModelFactory:
    clock = FakeClock()
    return ModelFactory(SETTINGS, api_keys or keys("deepseek", "nvidia", "groq"),
                        init=FakeInit(models), clock=clock, sleep=clock.sleep)


def test_reservation_is_released_when_the_call_fails() -> None:
    # Scenario a: every Developer model fails. Families it never really used must not
    # block QA.
    settings = Settings.model_validate({"models": {
        "developer": [ms("nvidia", "nemo", "nemotron")],
        "qa": [ms("nvidia", "nemo", "nemotron"), ms("groq", "qwen", "qwen")],
    }})
    clock = FakeClock()
    # FakeInit keys NVIDIA models by their bare id; the Developer's one call fails.
    f = ModelFactory(settings, keys("nvidia", "groq"),
                     init=FakeInit({"nemo": FakeChat([HTTPError(401)])}),
                     clock=clock, sleep=clock.sleep)
    run = RunContext(10_000)
    with pytest.raises(AllModelsFailed):
        f.chat("developer", run).invoke("x")
    assert run.families("developer") == set()
    qa = f.chat("qa", run).invoke("x")
    assert qa.spec.key == "nvidia:nemo"
    assert qa.attempts == []


def test_every_family_a_role_used_stays_blocked_for_the_partner() -> None:
    # Scenario b: the Developer succeeds with deepseek, later falls back to nemotron.
    # QA may use neither of them in this run.
    dev_model = FakeChat([reply(), HTTPError(401)])
    f = _factory({"deepseek:flash": dev_model})
    run = RunContext(10_000)
    assert f.chat("developer", run).invoke("x").spec.family == "deepseek"
    assert f.chat("developer", run).invoke("x").spec.family == "nemotron"
    assert run.families("developer") == {"deepseek", "nemotron"}

    qa = f.chat("qa", run).invoke("x")
    assert qa.spec.key == "groq:qwen"
    assert [(a.model, a.outcome) for a in qa.attempts] == [
        ("deepseek:flash", "skipped"), ("nvidia:nemo", "skipped")
    ]


def test_an_in_flight_call_reserves_its_family_for_parallel_branches() -> None:
    # While the Developer's call is in flight (parallel developer_write / qa_write),
    # QA must already skip that family.
    run = RunContext(10_000)
    seen: dict[str, Any] = {}

    class SlowDeveloperModel(FakeChat):
        def invoke(self, input: Any) -> AIMessage:
            seen["during"] = run.families("developer")
            seen["qa"] = f.chat("qa", run).invoke("x")
            return reply()

    f = _factory({"deepseek:flash": SlowDeveloperModel([])})
    assert f.chat("developer", run).invoke("x").spec.key == "deepseek:flash"
    assert seen["during"] == {"deepseek"}
    assert seen["qa"].spec.key == "nvidia:nemo"
    assert [a.outcome for a in seen["qa"].attempts] == ["skipped"]
    assert run.families("developer") == {"deepseek"}
    assert run.families("qa") == {"nemotron"}


def test_reservations_are_counted_and_released() -> None:
    run = RunContext(100)
    assert run.reserve_family("developer", "a")
    assert run.reserve_family("developer", "a")
    assert not run.reserve_family("qa", "a")
    run.release_family("developer", "a", used=False)
    assert not run.reserve_family("qa", "a")  # one reservation still open
    run.release_family("developer", "a", used=False)
    assert run.reserve_family("qa", "a")
    run.release_family("qa", "a", used=True)
    assert not run.reserve_family("developer", "a")
    assert run.reserve_family("analyst", "a")  # the Analyst is not part of the rule


# --- run registry -------------------------------------------------------------------------


def _usage(node: str, model: str, tokens: int) -> Usage:
    return Usage(node=node, model=model, input_tokens=tokens, output_tokens=0, latency_s=0.1)


def test_registry_gives_every_call_of_a_run_the_same_context() -> None:
    reg = RunRegistry(SETTINGS)
    a = reg.get(RunScope("r1", ()))
    assert reg.get(RunScope("r1", ())) is a
    assert reg.get(RunScope("r2", ())) is not a


def test_registry_rebuilds_budget_and_families_from_the_state() -> None:
    # A new process resumes the run after an interrupt: the context comes back from the
    # usage list in the graph state.
    history = [
        _usage("analyst", "groq:qwen", 1000),
        _usage("developer", "nvidia:nemo", 2000),
        _usage("qa", "groq:qwen", 500),
    ]
    run = RunRegistry(SETTINGS).get(RunScope("resumed", tuple(history)))
    assert run.usage.total_tokens == 3500
    assert run.families("developer") == {"nemotron"}
    assert run.families("qa") == {"qwen"}
    assert run.families("analyst") == set()
    assert not run.reserve_family("qa", "nemotron")


def test_registry_keeps_a_bounded_number_of_runs() -> None:
    reg = RunRegistry(SETTINGS, max_runs=2)
    first = reg.get(RunScope("r1", ()))
    reg.get(RunScope("r2", ()))
    reg.get(RunScope("r1", ()))  # r1 is the most recent now
    reg.get(RunScope("r3", ()))  # evicts r2
    assert reg.get(RunScope("r1", ())) is first
    assert len(reg._runs) == 2
    # An evicted run is rebuilt from its state when it comes back.
    assert reg.get(RunScope("r2", (_usage("qa", "groq:qwen", 7),))).usage.total_tokens == 7
