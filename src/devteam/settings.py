"""Loading `config.yaml` (design §13) and the API keys from `.env` (design §11).

Phase 1 adds the `sandbox` and `policy` sections, Phase 2 uses `workflow`,
Phase 3 adds `models`, `rate_limits` and `llm`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkflowSettings(BaseModel):
    max_attempts: int = Field(default=3, ge=1)
    max_spec_revisions: int = Field(default=2, ge=0)
    max_disputes_per_test: int = Field(default=2, ge=1)
    require_spec_approval: bool = True
    stagnation_detection: bool = True
    recursion_limit: int = Field(default=30, ge=10)
    token_budget_per_run: int = Field(default=120_000, ge=1)
    # Run the spec's examples as test_examples.py (§5.1). Off only for the benchmark's F-noex
    # configuration (§15.2): a one-test placeholder takes the file's place.
    example_tests: bool = True
    # Show the Developer's code to QA (§2 item 1, the first draft's design). Off in the
    # system; on only for the benchmark's F-see configuration (§15.2), which measures what
    # independent verification is worth. QA then writes its tests after the Developer.
    qa_sees_code: bool = False


class SandboxSettings(BaseModel):
    backend: Literal["docker", "subprocess"] = "docker"
    image: str = "devteam-sandbox:2"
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


Provider = Literal["groq", "mistralai", "nvidia", "google_genai", "deepseek", "anthropic"]
Role = Literal["analyst", "developer", "qa"]
StructuredMethod = Literal["json_schema", "function_calling", "json_mode"]


class ModelSpec(BaseModel):
    """One entry of a role's fallback chain (design §9.7, §13)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: Provider
    model: str = Field(min_length=1)
    family: str = Field(min_length=1)  # Developer and QA must not share one in a run (§9.4)
    temperature: float | None = Field(default=None, ge=0, le=2)
    fix_temperature: float | None = Field(default=None, ge=0, le=2)
    supports_temperature: bool = True
    max_tokens: int = Field(default=4000, gt=0)
    structured_method: StructuredMethod = "json_schema"

    @model_validator(mode="before")
    @classmethod
    def _anthropic_has_no_temperature(cls, data: Any) -> Any:
        # Claude rejects sampling parameters with a 400 (§9.3), whatever the config says.
        if isinstance(data, dict) and data.get("provider") == "anthropic":
            return {**data, "supports_temperature": False}
        return data

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"


class RateLimit(BaseModel):
    """Per-model limits; a missing value means "no limit we know of"."""

    model_config = ConfigDict(extra="forbid")

    rpm: int | None = Field(default=None, gt=0)  # requests per minute
    tpm: int | None = Field(default=None, gt=0)  # tokens per minute (input + output)
    rpd: int | None = Field(default=None, gt=0)  # requests per day
    tpd: int | None = Field(default=None, gt=0)  # tokens per day


class LLMSettings(BaseModel):
    request_timeout_s: float = Field(default=120, gt=0)
    max_tries: int = Field(default=3, ge=1)  # per model, for 429 and transient errors (§9.6)
    max_retry_wait_s: float = Field(default=60, gt=0)  # a longer retry-after moves on instead
    daily_limit_margin: float = Field(default=0.9, gt=0, le=1)
    quota_db: str = "runs/quota.sqlite"


class OutputSettings(BaseModel):
    """Where runs are stored (design §11): checkpoints, events, outputs."""

    runs_dir: str = "runs"

    @property
    def checkpoints(self) -> Path:
        return Path(self.runs_dir) / "checkpoints.sqlite"


class Settings(BaseModel):
    workflow: WorkflowSettings = Field(default_factory=WorkflowSettings)
    output: OutputSettings = Field(default_factory=OutputSettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    policy: PolicySettings = Field(default_factory=PolicySettings)
    models: dict[Role, list[ModelSpec]] = Field(default_factory=dict)
    rate_limits: dict[str, RateLimit] = Field(default_factory=dict)
    llm: LLMSettings = Field(default_factory=LLMSettings)

    def rate_limit(self, key: str) -> RateLimit:
        """Limits for `provider:model`: the exact entry, else `provider:*`, else none."""
        if key in self.rate_limits:
            return self.rate_limits[key]
        provider = key.split(":", 1)[0]
        return self.rate_limits.get(f"{provider}:*", RateLimit())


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

    def for_provider(self, provider: Provider) -> SecretStr | None:
        return {
            "groq": self.groq_api_key,
            "mistralai": self.mistral_api_key,
            "nvidia": self.nvidia_api_key,
            "google_genai": self.google_api_key,
            "deepseek": self.deepseek_api_key,
            "anthropic": self.anthropic_api_key,
        }[provider]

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
