from __future__ import annotations

from pathlib import Path

import pytest

from devteam.settings import ApiKeys, load_api_keys, load_settings

KEY_VARS = [
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "NVIDIA_API_KEY",
    "GOOGLE_API_KEY",
    "DEEPSEEK_API_KEY",
    "ANTHROPIC_API_KEY",
    "LANGSMITH_API_KEY",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keys from the developer's shell must not leak into these tests."""
    for name in KEY_VARS:
        monkeypatch.delenv(name, raising=False)


def test_reads_keys_from_env_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=gsk-test\nMISTRAL_API_KEY=mis-test\n", encoding="utf-8")
    keys = load_api_keys(env)
    assert keys.groq_api_key is not None
    assert keys.groq_api_key.get_secret_value() == "gsk-test"
    assert keys.mistral_api_key is not None
    assert keys.mistral_api_key.get_secret_value() == "mis-test"
    assert keys.nvidia_api_key is None


def test_empty_and_missing_keys_are_unset(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("NVIDIA_API_KEY=\nGOOGLE_API_KEY=   \n", encoding="utf-8")
    keys = load_api_keys(env)
    assert all(getattr(keys, name.lower()) is None for name in KEY_VARS)


def test_missing_env_file_is_not_an_error(tmp_path: Path) -> None:
    keys = load_api_keys(tmp_path / "does-not-exist.env")
    assert keys == ApiKeys(_env_file=None)
    assert keys.groq_api_key is None


def test_environment_variable_wins_over_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.setenv("GROQ_API_KEY", "from-env")
    keys = load_api_keys(env)
    assert keys.groq_api_key is not None
    assert keys.groq_api_key.get_secret_value() == "from-env"


def test_empty_environment_variable_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    assert load_api_keys(None).deepseek_api_key is None


def test_unrelated_env_file_entries_are_ignored(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("SOMETHING_ELSE=1\nANTHROPIC_API_KEY=sk-ant-test\n", encoding="utf-8")
    keys = load_api_keys(env)
    assert keys.anthropic_api_key is not None


def test_key_values_are_hidden_in_repr(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("LANGSMITH_API_KEY=very-secret-value\n", encoding="utf-8")
    keys = load_api_keys(env)
    assert "very-secret-value" not in repr(keys)
    assert "very-secret-value" not in str(keys)


def test_config_yaml_loading_is_unchanged(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "missing.yaml").workflow.max_attempts == 3
    cfg = tmp_path / "config.yaml"
    cfg.write_text("workflow:\n  max_attempts: 5\n", encoding="utf-8")
    assert load_settings(cfg).workflow.max_attempts == 5
