"""Loading `config.yaml` (design §13) and the API keys from `.env` (design §11).

Phase 1 adds the `sandbox` and `policy` sections, Phase 2 uses `workflow`.
Model and rate limit settings are added in Phase 3.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkflowSettings(BaseModel):
    max_attempts: int = Field(default=3, ge=1)
    max_spec_revisions: int = Field(default=2, ge=0)
    max_disputes_per_test: int = Field(default=2, ge=1)
    require_spec_approval: bool = True
    stagnation_detection: bool = True
    recursion_limit: int = Field(default=30, ge=10)
    token_budget_per_run: int = Field(default=60_000, ge=1)


class SandboxSettings(BaseModel):
    backend: Literal["docker", "subprocess"] = "docker"
    image: str = "devteam-sandbox:1"
    total_timeout_s: float = Field(default=60, gt=0)
    per_test_timeout_s: float = Field(default=5, gt=0)
    memory: str = "256m"
    cpus: float = Field(default=1.0, gt=0)
    pids_limit: int = Field(default=64, ge=16)
    tmpfs_size: str = "64m"
    log_max_size: str = "1m"

    @property
    def pytest_timeout_s(self) -> float:
        """pytest gets most of the total budget, leaving time to write the report."""
        return max(self.total_timeout_s - 15, self.total_timeout_s * 0.6)

    @property
    def tool_timeout_s(self) -> float:
        return max(self.total_timeout_s / 2, 10)


class PolicySettings(BaseModel):
    allowed_imports: list[str] = Field(default_factory=list)  # extra non-stdlib modules (v2)
    banned_modules: list[str] = Field(
        default_factory=lambda: [
            "os", "subprocess", "socket", "shutil", "ctypes", "multiprocessing",
            "threading", "importlib", "pickle", "signal", "pathlib",
        ]
    )
    mypy_strict: bool = True


class Settings(BaseModel):
    workflow: WorkflowSettings = Field(default_factory=WorkflowSettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    policy: PolicySettings = Field(default_factory=PolicySettings)


def load_settings(path: str | Path = "config.yaml") -> Settings:
    """Return default settings if the file does not exist."""
    p = Path(path)
    if not p.exists():
        return Settings()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return Settings.model_validate(data)


class ApiKeys(BaseSettings):
    """Provider API keys. `None` means the key is not set.

    Real environment variables take precedence over the `.env` file. Keys are
    `SecretStr`, so they do not show up in reprs, logs or tracebacks.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mistral_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    nvidia_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None
    deepseek_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    langsmith_api_key: SecretStr | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        # `.env.example` ships with empty values; an empty key must not count as set.
        if isinstance(value, str) and not value.strip():
            return None
        return value


def load_api_keys(env_file: str | Path | None = ".env") -> ApiKeys:
    """Read the keys from the environment and `env_file` (`None`: environment only).

    A missing `env_file` is not an error.
    """
    return ApiKeys(_env_file=env_file)
