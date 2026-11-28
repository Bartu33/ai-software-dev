"""Ping tests. No request leaves the machine: models are fakes or built but never invoked."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import SecretStr

from devteam.llm import ping
from devteam.llm.ping import (
    NVIDIA_BASE_URL,
    PING_MODELS,
    PROMPT,
    PingResult,
    build_model,
    exit_code,
    format_table,
    ping_all,
    ping_one,
    short_error,
)
from devteam.settings import ApiKeys


class FakeModel:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.prompts: list[str] = []

    def invoke(self, input: str) -> Any:
        self.prompts.append(input)
        if self.error is not None:
            raise self.error
        return "OK"


def ticking_clock() -> Iterator[float]:
    t = 0.0
    while True:
        yield t
        t += 0.5


def keys(**values: str) -> ApiKeys:
    return ApiKeys(_env_file=None, **{k: SecretStr(v) for k, v in values.items()})


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [
        "MISTRAL_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY"
    ]:
        monkeypatch.delenv(name, raising=False)


def test_ping_models_cover_the_free_pool() -> None:
    assert PING_MODELS == {
        "groq": "openai/gpt-oss-20b",
        "mistralai": "codestral-latest",
        "nvidia": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "google_genai": "gemini-3.5-flash-lite",
        "deepseek": "deepseek-flash",
    }


def test_missing_key_is_skipped_without_building_a_model() -> None:
    def build(*_: Any) -> FakeModel:
        raise AssertionError("must not be called")

    result = ping_one("nvidia", "m", None, build)
    assert result.status == "SKIPPED"
    assert result.seconds is None


def test_success_and_failure_with_timing() -> None:
    clock = ticking_clock().__next__
    ok_model = FakeModel()
    ok = ping_one("groq", "m", SecretStr("k"), lambda *_: ok_model, clock)
    assert ok == PingResult("groq", "m", "OK", 0.5)
    assert ok_model.prompts == [PROMPT]

    failing = FakeModel(RuntimeError("429"))
    bad = ping_one("mistralai", "m", SecretStr("k"), lambda *_: failing, clock)
    assert bad.status == "FAIL"
    assert bad.error == "RuntimeError: 429"
    assert bad.seconds == 0.5


def test_ping_all_only_calls_configured_providers() -> None:
    called: list[tuple[str, str, str]] = []

    def build(provider: str, model: str, api_key: SecretStr) -> FakeModel:
        called.append((provider, model, api_key.get_secret_value()))
        return FakeModel()

    results = ping_all(keys(groq_api_key="g", mistral_api_key="m"), build)
    assert [(r.provider, r.status) for r in results] == [
        ("groq", "OK"),
        ("mistralai", "OK"),
        ("nvidia", "SKIPPED"),
        ("google_genai", "SKIPPED"),
        ("deepseek", "SKIPPED"),
    ]
    assert called == [("groq", "openai/gpt-oss-20b", "g"), ("mistralai", "codestral-latest", "m")]


@pytest.mark.parametrize(
    ("field", "provider"),
    [("google_api_key", "google_genai"), ("deepseek_api_key", "deepseek")],
)
def test_key_field_maps_to_its_provider(field: str, provider: str) -> None:
    results = ping_all(keys(**{field: "x"}), lambda *_: FakeModel())
    assert {r.provider: r.status for r in results} == {
        p: "OK" if p == provider else "SKIPPED" for p in PING_MODELS
    }


def test_exit_code_is_non_zero_only_on_failure() -> None:
    skipped = PingResult("nvidia", "m", "SKIPPED")
    ok = PingResult("groq", "m", "OK", 0.1)
    fail = PingResult("mistralai", "m", "FAIL", 0.1, "boom")
    assert exit_code([ok, skipped]) == 0
    assert exit_code([skipped, skipped]) == 0
    assert exit_code([ok, fail, skipped]) == 1


def test_short_error_hides_the_key_and_is_truncated() -> None:
    exc = ValueError("bad key sk-secret-123 rejected\nsecond line")
    text = short_error(exc, SecretStr("sk-secret-123"))
    assert text == "ValueError: bad key *** rejected"
    long = short_error(RuntimeError("x" * 500))
    assert len(long) == ping.MAX_ERROR_CHARS
    assert long.endswith("...")
    assert short_error(TimeoutError()) == "TimeoutError"


def test_short_error_extracts_the_provider_message() -> None:
    exc = RuntimeError(
        "Error response 402 while fetching https://api.example.com/v1/chat/completions: "
        '{"object":"error","message":"You need a subscription to access this API.","code":"2314"}'
    )
    assert short_error(exc) == "RuntimeError: 402 You need a subscription to access this API."


def test_format_table() -> None:
    table = format_table(
        [
            PingResult("groq", "openai/gpt-oss-20b", "OK", 0.123),
            PingResult("nvidia", "k", "SKIPPED", error="API key not set"),
        ]
    )
    lines = table.splitlines()
    assert lines[0].split() == ["provider", "model", "status", "time", "error"]
    assert lines[2].split() == ["groq", "openai/gpt-oss-20b", "OK", "0.12s"]
    assert lines[3].split()[:4] == ["nvidia", "k", "SKIPPED", "-"]


def test_main_prints_table_and_returns_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ping, "load_api_keys", lambda: keys(groq_api_key="g"))
    monkeypatch.setattr(ping, "build_model", lambda *_: FakeModel(RuntimeError("down")))
    assert ping.main() == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "RuntimeError: down" in out


def test_main_with_no_keys(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ping, "load_api_keys", lambda: keys())
    assert ping.main() == 0
    assert "No API keys set" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("provider", "cls", "extra"),
    [
        ("groq", "ChatGroq", {}),
        ("mistralai", "ChatMistralAI", {}),
        ("google_genai", "ChatGoogleGenerativeAI", {}),
        ("deepseek", "ChatDeepSeek", {}),
        ("nvidia", "ChatOpenAI", {"openai_api_base": NVIDIA_BASE_URL}),
    ],
)
def test_build_model_constructs_the_provider_client_offline(
    provider: str, cls: str, extra: dict[str, str]
) -> None:
    model: Any = build_model(provider, PING_MODELS[provider], SecretStr("fake-key"))
    assert type(model).__name__ == cls
    assert model.max_retries == 0
    limit = getattr(model, "max_tokens", None) or getattr(model, "max_output_tokens", None)
    assert limit == ping.MAX_TOKENS
    for attr, value in extra.items():
        assert getattr(model, attr) == value
