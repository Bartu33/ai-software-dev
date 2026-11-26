"""Loading `config.yaml` (design §13).

Phase 1 adds the `sandbox` and `policy` sections, Phase 2 uses `workflow`.
Model and rate limit settings are added in Phase 3.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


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
