"""Live role check, run offline with fake models."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from pydantic import SecretStr

from devteam.llm import check
from devteam.llm.factory import ModelFactory
from devteam.settings import ApiKeys, Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ["GROQ_API_KEY", "NVIDIA_API_KEY", "DEEPSEEK_API_KEY", "GOOGLE_API_KEY"]:
        monkeypatch.delenv(name, raising=False)


class Fake:
    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.prompts: list[Any] = []

    def invoke(self, input: Any) -> AIMessage:
        self.prompts.append(input)
        if self.fail:
            raise RuntimeError("Error code: 401")
        return AIMessage(
            content="OK",
            usage_metadata={"input_tokens": 12, "output_tokens": 3, "total_tokens": 15},
        )

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Fake:
        return self


SETTINGS = Settings.model_validate(
    {
        "models": {
            "analyst": [{"provider": "groq", "model": "a", "family": "gpt-oss"}],
            "developer": [
                {"provider": "deepseek", "model": "d", "family": "deepseek"},
                {"provider": "groq", "model": "b", "family": "gpt-oss"},
            ],
            "qa": [{"provider": "nvidia", "model": "q", "family": "nemotron"}],
        }
    }
)


def make_factory() -> tuple[ModelFactory, dict[str, Any]]:
    built: dict[str, Any] = {}

    def init(model: str, **kwargs: Any) -> Fake:
        built[model] = kwargs
        return Fake(fail=model.startswith("deepseek"))

    keys = ApiKeys(
        _env_file=None, groq_api_key=SecretStr("gsk-x"), deepseek_api_key=SecretStr("sk-x")
    )
    return ModelFactory(SETTINGS, keys, init=init, sleep=lambda _: None), built


def test_every_role_is_checked_through_its_chain() -> None:
    factory, built = make_factory()
    checks = check.check_roles(factory, SETTINGS)
    assert [(c.role, c.result.spec.key if c.result else None) for c in checks] == [
        ("analyst", "groq:a"),
        ("developer", "groq:b"),  # deepseek failed, fell back
        ("qa", None),  # no NVIDIA key
    ]
    assert all(kwargs["max_tokens"] == check.MAX_TOKENS for kwargs in built.values())
    table = check.format_table(checks)
    assert "deepseek:d failed: RuntimeError: Error code: 401" in table
    assert "no model has an API key" in table
    row = next(line for line in table.splitlines() if line.startswith("analyst"))
    assert row.split()[:5] == ["analyst", "groq:a", "OK", "12", "3"]


def test_main_prints_total_tokens_and_fails_when_a_role_has_no_model(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    factory, _ = make_factory()
    monkeypatch.setattr(check, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(check, "load_api_keys", lambda: factory.keys)
    monkeypatch.setattr(ModelFactory, "from_settings", classmethod(lambda cls, s, k: factory))
    assert check.main() == 1
    assert "total tokens: 30" in capsys.readouterr().out
