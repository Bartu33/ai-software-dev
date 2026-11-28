"""Model factory and fallback chains (design §9.4, §9.6, §9.7).

No request leaves the machine: models are fakes, and the one real client is built but
never invoked. A fake clock records the retry waits instead of sleeping.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel, SecretStr

from devteam.llm.factory import (
    NVIDIA_BASE_URL,
    AllModelsFailed,
    ModelFactory,
    RunContext,
    build,
    estimate_tokens,
    is_transient,
    retry_after,
    status_code,
    temperature_for,
)
from devteam.llm.quota import QuotaTracker
from devteam.llm.rate_limit import RateLimiter
from devteam.llm.usage import BudgetExceeded
from devteam.settings import ApiKeys, ModelSpec, RateLimit, Settings

KEY_VARS = [
    "MISTRAL_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "GOOGLE_API_KEY",
    "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in KEY_VARS:
        monkeypatch.delenv(name, raising=False)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class HTTPError(Exception):
    """Shaped like the provider SDK errors: status_code + response.headers."""

    def __init__(self, status: int, headers: dict[str, str] | None = None) -> None:
        super().__init__(f"Error code: {status}")
        self.status_code = status
        self.response = httpx.Response(status, headers=headers or {})


def reply(input_tokens: int = 10, output_tokens: int = 5) -> AIMessage:
    return AIMessage(
        content="OK",
        usage_metadata={
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    )


class FakeChat:
    """Plays its script: an exception is raised, anything else is returned."""

    def __init__(self, script: list[Any], clock: FakeClock | None = None) -> None:
        self.script = list(script)
        self.calls = 0
        self.clock = clock
        self.structured: dict[str, Any] | None = None

    def invoke(self, input: Any) -> Any:
        self.calls += 1
        if self.clock is not None:
            self.clock.now += 1.5  # latency
        item = self.script.pop(0) if self.script else reply()
        if isinstance(item, BaseException):
            raise item
        return item

    def with_structured_output(
        self, schema: Any, *, include_raw: bool = False, **kwargs: Any
    ) -> FakeChat:
        self.structured = {"schema": schema, "include_raw": include_raw, **kwargs}
        return self


class FakeInit:
    def __init__(self, models: dict[str, FakeChat]) -> None:
        self.models = models
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, model: str, **kwargs: Any) -> FakeChat:
        self.calls.append((model, kwargs))
        return self.models.setdefault(model, FakeChat([]))


def ms(provider: str, model: str, family: str, **extra: Any) -> dict[str, Any]:
    return {"provider": provider, "model": model, "family": family, "max_tokens": 100, **extra}


def make_settings(models: dict[str, list[dict[str, Any]]], **extra: Any) -> Settings:
    return Settings.model_validate({"models": models, **extra})


def keys(*providers: str) -> ApiKeys:
    names = {
        "groq": "groq_api_key", "nvidia": "nvidia_api_key", "google_genai": "google_api_key",
        "deepseek": "deepseek_api_key", "anthropic": "anthropic_api_key",
        "mistralai": "mistral_api_key",
    }
    return ApiKeys(_env_file=None, **{names[p]: SecretStr(f"key-{p}") for p in providers})


def factory(
    settings: Settings,
    api_keys: ApiKeys,
    models: dict[str, FakeChat],
    clock: FakeClock,
    quota: QuotaTracker | None = None,
) -> tuple[ModelFactory, FakeInit]:
    init = FakeInit(models)
    return (
        ModelFactory(
            settings, api_keys, quota=quota, init=init, clock=clock, sleep=clock.sleep
        ),
        init,
    )


TWO_MODELS = {
    "developer": [ms("deepseek", "flash", "deepseek"), ms("groq", "big", "gpt-oss")],
}


# --- build -----------------------------------------------------------------------------


def test_build_passes_limits_and_disables_sdk_retries() -> None:
    init = FakeInit({})
    spec = ModelSpec(provider="groq", model="m", family="f", temperature=0.2, max_tokens=123)
    build(spec, SecretStr("k"), timeout_s=7, init=init)
    assert init.calls == [
        (
            "groq:m",
            {"api_key": "k", "max_tokens": 123, "max_retries": 0, "timeout": 7,
             "temperature": 0.2},
        )
    ]


def test_nvidia_goes_through_the_openai_compatible_endpoint() -> None:
    init = FakeInit({})
    build(ModelSpec(provider="nvidia", model="org/m", family="f"), SecretStr("k"), init=init)
    model, kwargs = init.calls[0]
    assert model == "org/m"
    assert kwargs["model_provider"] == "openai"
    assert kwargs["base_url"] == NVIDIA_BASE_URL


def test_fix_mode_uses_the_fix_temperature() -> None:
    spec = ModelSpec(provider="groq", model="m", family="f", temperature=0.2, fix_temperature=0.4)
    assert temperature_for(spec) == 0.2
    assert temperature_for(spec, fix_mode=True) == 0.4
    plain = ModelSpec(provider="groq", model="m", family="f", temperature=0.3)
    assert temperature_for(plain, fix_mode=True) == 0.3


def test_anthropic_never_gets_a_temperature() -> None:
    # Even if the config asks for one: Claude answers sampling parameters with a 400 (§9.3).
    spec = ModelSpec.model_validate(
        {"provider": "anthropic", "model": "claude-sonnet-5-5", "family": "claude",
         "temperature": 0.5, "fix_temperature": 0.7, "supports_temperature": True}
    )
    assert spec.supports_temperature is False
    init = FakeInit({})
    build(spec, SecretStr("k"), init=init)
    build(spec, SecretStr("k"), fix_mode=True, init=init)
    assert all("temperature" not in kwargs for _, kwargs in init.calls)


def test_build_constructs_a_real_client_offline() -> None:
    spec = ModelSpec(provider="deepseek", model="deepseek-flash", family="deepseek",
                     temperature=0.2, max_tokens=321)
    model: Any = build(spec, SecretStr("fake-key"))
    assert type(model).__name__ == "ChatDeepSeek"
    assert (model.max_retries, model.max_tokens, model.temperature) == (0, 321, 0.2)


# --- chain -----------------------------------------------------------------------------


def test_provider_without_key_is_skipped_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    clock = FakeClock()
    f, init = factory(make_settings(TWO_MODELS), keys("groq"), {}, clock)
    with caplog.at_level(logging.WARNING):
        result = f.chat("developer", RunContext(10_000)).invoke("hi")
    assert result.spec.key == "groq:big"
    assert [m for m, _ in init.calls] == ["groq:big"]
    assert "skipping deepseek:flash, no API key for deepseek" in caplog.text


def test_no_usable_model_raises() -> None:
    f, _ = factory(make_settings(TWO_MODELS), keys(), {}, FakeClock())
    with pytest.raises(AllModelsFailed, match="no model has an API key"):
        f.chat("developer", RunContext(10_000)).invoke("hi")
    with pytest.raises(ValueError, match="no models configured"):
        f.chat("qa", RunContext(10_000))


def test_429_is_retried_honoring_retry_after_then_falls_back() -> None:
    clock = FakeClock()
    limited = HTTPError(429, {"retry-after": "2"})
    models = {"deepseek:flash": FakeChat([limited, limited, limited])}
    f, _ = factory(make_settings(TWO_MODELS), keys("deepseek", "groq"), models, clock)
    result = f.chat("developer", RunContext(10_000)).invoke("hi")
    assert models["deepseek:flash"].calls == 3  # at most 3 tries (§9.6)
    assert clock.sleeps == [2, 2]
    assert result.spec.key == "groq:big"
    assert [(a.model, a.outcome) for a in result.attempts] == [("deepseek:flash", "failed")]


def test_real_openai_rate_limit_error_is_understood() -> None:
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(429, headers={"retry-after-ms": "1500"}, request=request)
    exc = openai.RateLimitError("rate limited", response=response, body=None)
    assert status_code(exc) == 429
    assert retry_after(exc) == 1.5
    assert is_transient(exc)


def test_transient_error_without_retry_after_backs_off_and_recovers() -> None:
    clock = FakeClock()
    models = {"deepseek:flash": FakeChat([TimeoutError("read timed out"), HTTPError(503)])}
    f, _ = factory(make_settings(TWO_MODELS), keys("deepseek", "groq"), models, clock)
    result = f.chat("developer", RunContext(10_000)).invoke("hi")
    assert result.spec.key == "deepseek:flash"
    assert result.attempts == []
    assert clock.sleeps == [1, 2]  # exponential backoff


def test_non_retryable_error_moves_on_at_once() -> None:
    clock = FakeClock()
    models = {"deepseek:flash": FakeChat([HTTPError(401)])}
    f, _ = factory(make_settings(TWO_MODELS), keys("deepseek", "groq"), models, clock)
    result = f.chat("developer", RunContext(10_000)).invoke("hi")
    assert models["deepseek:flash"].calls == 1
    assert clock.sleeps == []
    assert result.spec.key == "groq:big"


def test_very_long_retry_after_moves_on_instead_of_waiting() -> None:
    clock = FakeClock()
    models = {"deepseek:flash": FakeChat([HTTPError(429, {"retry-after": "3600"})])}
    f, _ = factory(make_settings(TWO_MODELS), keys("deepseek", "groq"), models, clock)
    assert f.chat("developer", RunContext(10_000)).invoke("hi").spec.key == "groq:big"
    assert clock.sleeps == []


def test_all_models_failing_raises_with_every_reason() -> None:
    models = {"deepseek:flash": FakeChat([HTTPError(400)]), "groq:big": FakeChat([HTTPError(404)])}
    f, _ = factory(make_settings(TWO_MODELS), keys("deepseek", "groq"), models, FakeClock())
    with pytest.raises(AllModelsFailed) as info:
        f.chat("developer", RunContext(10_000)).invoke("hi")
    assert [a.model for a in info.value.attempts] == ["deepseek:flash", "groq:big"]


def test_missing_provider_package_counts_as_a_failed_model() -> None:
    clock = FakeClock()

    def init(model: str, **kwargs: Any) -> FakeChat:
        if model.startswith("deepseek"):
            raise ImportError("langchain-deepseek is not installed")
        return FakeChat([])

    f = ModelFactory(make_settings(TWO_MODELS), keys("deepseek", "groq"), init=init,
                     clock=clock, sleep=clock.sleep)
    assert f.chat("developer", RunContext(10_000)).invoke("hi").spec.key == "groq:big"


def test_developer_and_qa_never_share_a_family_in_a_run() -> None:
    settings = make_settings(
        {
            "developer": [ms("deepseek", "flash", "deepseek"), ms("nvidia", "nemo", "nemotron")],
            "qa": [ms("nvidia", "nemo", "nemotron"), ms("groq", "qwen", "qwen")],
            "analyst": [ms("nvidia", "nemo", "nemotron")],
        }
    )
    models = {"deepseek:flash": FakeChat([HTTPError(401)])}
    f, _ = factory(settings, keys("deepseek", "nvidia", "groq"), models, FakeClock())
    run = RunContext(10_000)
    assert f.chat("developer", run).invoke("x").spec.family == "nemotron"  # fell back
    qa = f.chat("qa", run).invoke("x")
    assert qa.spec.key == "groq:qwen"
    assert [(a.model, a.outcome) for a in qa.attempts] == [("nvidia:nemo", "skipped")]
    # The rule is only between Developer and QA; the Analyst may use any family.
    assert f.chat("analyst", run).invoke("x").spec.family == "nemotron"
    # A new run starts with no families taken.
    assert f.chat("qa", RunContext(10_000)).invoke("x").spec.key == "nvidia:nemo"


def test_model_near_its_daily_limit_is_tried_last(tmp_path: Path) -> None:
    settings = make_settings(
        TWO_MODELS, rate_limits={"deepseek:flash": {"rpd": 10}}
    )
    quota = QuotaTracker(tmp_path / "q.sqlite", settings.rate_limit,
                         today=lambda: date(2026, 11, 28))
    for _ in range(9):
        quota.record("deepseek", "flash")
    f, _ = factory(settings, keys("deepseek", "groq"), {}, FakeClock(), quota)
    result = f.chat("developer", RunContext(10_000)).invoke("hi")
    assert result.spec.key == "groq:big"
    assert quota.used("groq", "big").requests == 1
    assert quota.used("groq", "big").tokens == 15


def test_usage_is_recorded_from_the_raw_message_of_structured_output() -> None:
    class Out(BaseModel):
        word: str

    clock = FakeClock()
    raw = reply(input_tokens=40, output_tokens=12)
    models = {"deepseek:flash": FakeChat([{"raw": raw, "parsed": None, "parsing_error": None}],
                                         clock)}
    settings = make_settings(
        {"developer": [ms("deepseek", "flash", "deepseek", structured_method="function_calling")]}
    )
    f, _ = factory(settings, keys("deepseek"), models, clock)
    run = RunContext(10_000)
    result = f.structured("developer", Out, run).invoke("hi")
    # Each model uses its own structured-output method; include_raw keeps schema errors
    # from raising, so they go to the repair call instead of the next model (§9.7, §9.8).
    assert models["deepseek:flash"].structured == {
        "schema": Out, "include_raw": True, "method": "function_calling"
    }
    assert result.usage == {"node": "developer", "model": "deepseek:flash", "input_tokens": 40,
                            "output_tokens": 12, "latency_s": 1.5}
    assert run.usage.total_tokens == 52


def test_budget_overrun_aborts_the_run() -> None:
    models = {"deepseek:flash": FakeChat([reply(80, 30)])}
    f, _ = factory(make_settings(TWO_MODELS), keys("deepseek", "groq"), models, FakeClock())
    run = RunContext(budget=100)
    chain = f.chat("developer", run)
    with pytest.raises(BudgetExceeded) as info:
        chain.invoke("hi")
    assert info.value.status == "aborted"
    assert run.usage.total_tokens == 110
    with pytest.raises(BudgetExceeded):  # later calls do not even reach a model
        chain.invoke("hi")
    assert models["deepseek:flash"].calls == 1
    assert "groq:big" not in models


def test_rate_limiter_gets_the_estimate_and_then_the_real_usage() -> None:
    clock = FakeClock()
    seen: list[tuple[str, str, int]] = []

    class SpyLimiter(RateLimiter):
        def acquire(self, key: str, tokens: int) -> Any:
            seen.append(("acquire", key, tokens))
            return super().acquire(key, tokens)

        def settle(self, reservation: Any, actual_tokens: int) -> None:
            seen.append(("settle", reservation.key, actual_tokens))
            super().settle(reservation, actual_tokens)

    settings = make_settings(TWO_MODELS)
    limiter = SpyLimiter(lambda _: RateLimit(), clock=clock, sleep=clock.sleep)
    models = {"deepseek:flash": FakeChat([HTTPError(500), reply(10, 5)])}
    f = ModelFactory(settings, keys("deepseek"), limiter=limiter, init=FakeInit(models),
                     clock=clock, sleep=clock.sleep)
    f.chat("developer", RunContext(10_000)).invoke("x" * 30)
    estimate = estimate_tokens("x" * 30) + 100  # input + max_tokens
    assert seen == [
        ("acquire", "deepseek:flash", estimate),
        ("settle", "deepseek:flash", 0),  # the failed try gives its tokens back
        ("acquire", "deepseek:flash", estimate),
        ("settle", "deepseek:flash", 15),
    ]


def test_error_helpers_look_through_wrapped_exceptions() -> None:
    try:
        try:
            raise HTTPError(429, {"retry-after": "4"})
        except HTTPError as inner:
            raise RuntimeError("Error calling model") from inner
    except RuntimeError as outer:
        assert status_code(outer) == 429
        assert retry_after(outer) == 4
    gemini = RuntimeError("429 RESOURCE_EXHAUSTED. {'details': [{'retryDelay': '31s'}]}")
    assert status_code(gemini) == 429
    assert retry_after(gemini) == 31
    assert not is_transient(ValueError("bad schema"))
    assert is_transient(ConnectionError("reset"))
    assert not is_transient(BudgetExceeded(2, 1))


def test_request_too_large_is_not_retried() -> None:
    from devteam.llm.factory import is_transient

    class RateLimitError(Exception):
        status_code = 429

    too_large = RateLimitError("Request too large for model `x` on output tokens per minute")
    assert not is_transient(too_large)
    assert is_transient(RateLimitError("Rate limit reached for model `x`"))


# --- parallel branches ----------------------------------------------------------------


def test_models_are_built_one_at_a_time() -> None:
    """Developer and QA build their first models in two threads at once; LangChain imports
    provider packages while building, and parallel imports can deadlock. Building is
    serialized, so at most one build runs at any moment."""
    import threading
    import time as _time

    active = 0
    peak = 0
    guard = threading.Lock()

    def slow_init(model: str, **kwargs: Any) -> FakeChat:
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        _time.sleep(0.05)
        with guard:
            active -= 1
        return FakeChat([])

    settings = make_settings({
        "developer": [ms("groq", "dev", "a")],
        "qa": [ms("nvidia", "qa", "b")],
    })
    fac = ModelFactory(settings, keys("groq", "nvidia"), init=slow_init)
    specs = [settings.models["developer"][0], settings.models["qa"][0]] * 3
    threads = [threading.Thread(target=fac.build, args=(spec,)) for spec in specs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1


def test_preload_providers() -> None:
    from devteam.llm.factory import preload_providers

    assert preload_providers({"groq", "nvidia", "google_genai", "unknown"}) == []
