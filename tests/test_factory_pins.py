"""Pinning a role to one model (tournament): no fallback, shared limits, config lookup."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from devteam.llm.factory import AllModelsFailed, ModelFactory, RunContext
from devteam.schemas import CodeArtifact
from devteam.settings import ApiKeys, Settings
from tests.agent_fakes import FakeInit, FakeModel, ok


def settings() -> Settings:
    def entry(key: str, family: str, max_tokens: int = 500) -> dict[str, object]:
        provider, model = key.split(":", 1)
        return {"provider": provider, "model": model, "family": family,
                "max_tokens": max_tokens}

    return Settings.model_validate({
        "models": {
            "analyst": [entry("groq:a", "fa")],
            "developer": [entry("deepseek:d1", "fd"), entry("groq:d2", "fg", 900)],
            "qa": [entry("groq:q", "fq"), entry("groq:d2", "fg", 700)],
        }
    })


def keys(**extra: str) -> ApiKeys:
    values = {"groq_api_key": SecretStr("g"), "deepseek_api_key": SecretStr("d")}
    values.update({k: SecretStr(v) for k, v in extra.items()})
    return ApiKeys(_env_file=None, **values)  # type: ignore[arg-type]


def test_pinned_role_uses_only_that_model() -> None:
    factory = ModelFactory(settings(), keys())
    pinned = factory.pinned({"developer": "groq:d2"})
    assert [s.key for s in pinned.available("developer")] == ["groq:d2"]
    assert [s.key for s in pinned.available("qa")] == ["groq:q", "groq:d2"]  # not pinned
    assert pinned.limiter is factory.limiter
    assert factory.pins == {}  # the original factory is unchanged


def test_spec_for_prefers_the_roles_own_entry() -> None:
    factory = ModelFactory(settings(), keys())
    assert factory.spec_for("developer", "groq:d2").max_tokens == 900
    assert factory.spec_for("qa", "groq:d2").max_tokens == 700
    assert factory.spec_for("analyst", "deepseek:d1").key == "deepseek:d1"  # another role's


def test_unknown_model_or_missing_key_is_rejected() -> None:
    factory = ModelFactory(settings(), keys())
    with pytest.raises(ValueError, match=r"not in config.yaml"):
        factory.pinned({"developer": "groq:nope"})
    no_deepseek = ModelFactory(settings(), ApiKeys(_env_file=None, groq_api_key=SecretStr("g")))
    with pytest.raises(ValueError, match="no API key for deepseek"):
        no_deepseek.pinned({"developer": "deepseek:d1"})


def test_a_pinned_model_that_fails_does_not_fall_back() -> None:
    class BadRequest(Exception):
        status_code = 400

    models = {"deepseek:d1": FakeModel([BadRequest("boom")]),
              "groq:d2": FakeModel([ok(CodeArtifact(code="x = 1", notes=""))])}
    factory = ModelFactory(settings(), keys(), init=FakeInit(models), sleep=lambda _: None)
    chain = factory.pinned({"developer": "deepseek:d1"}).structured(
        "developer", CodeArtifact, RunContext(10_000)
    )
    with pytest.raises(AllModelsFailed) as info:
        chain.invoke("write it")
    assert [a.model for a in info.value.attempts] == ["deepseek:d1"]
    assert models["groq:d2"].inputs == []
