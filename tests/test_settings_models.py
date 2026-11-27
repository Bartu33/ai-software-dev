"""`models`, `rate_limits` and `llm` sections of config.yaml (design §13)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from devteam.settings import ModelSpec, RateLimit, Settings, load_settings

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config.yaml"


def test_repo_config_has_a_chain_for_every_role() -> None:
    settings = load_settings(REPO_CONFIG)
    assert set(settings.models) == {"analyst", "developer", "qa"}
    assert all(len(chain) >= 2 for chain in settings.models.values())
    # The primaries of the two independent roles come from different families (§9.4).
    assert settings.models["developer"][0].family != settings.models["qa"][0].family
    assert settings.rate_limit("groq:openai/gpt-oss-20b").tpm == 8000


def test_defaults_without_models() -> None:
    settings = Settings()
    assert settings.models == {}
    assert settings.llm.max_tries == 3
    assert settings.llm.quota_db == "runs/quota.sqlite"


def test_rate_limit_lookup_exact_then_wildcard_then_none() -> None:
    settings = Settings.model_validate(
        {"rate_limits": {"nvidia:*": {"rpm": 40}, "nvidia:special": {"rpm": 5, "tpd": 100}}}
    )
    assert settings.rate_limit("nvidia:special") == RateLimit(rpm=5, tpd=100)
    assert settings.rate_limit("nvidia:other") == RateLimit(rpm=40)
    assert settings.rate_limit("groq:x") == RateLimit()


def test_model_spec_key_and_validation() -> None:
    spec = ModelSpec(provider="groq", model="openai/gpt-oss-20b", family="gpt-oss")
    assert spec.key == "groq:openai/gpt-oss-20b"
    with pytest.raises(ValidationError):
        ModelSpec.model_validate({"provider": "groq", "model": "m"})  # family is required
    with pytest.raises(ValidationError):
        ModelSpec.model_validate({"provider": "openrouter", "model": "m", "family": "f"})
    with pytest.raises(ValidationError):
        ModelSpec.model_validate(
            {"provider": "groq", "model": "m", "family": "f", "temprature": 0.2}  # typo
        )


def test_unknown_role_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(
            {"models": {"reviewer": [{"provider": "groq", "model": "m", "family": "f"}]}}
        )
