"""Loading `config.yaml` (design §13).

Phase 2 only uses the `workflow` section. Model, sandbox and policy settings
are added in the phases that need them.
"""

from __future__ import annotations

from pathlib import Path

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


class Settings(BaseModel):
    workflow: WorkflowSettings = Field(default_factory=WorkflowSettings)


def load_settings(path: str | Path = "config.yaml") -> Settings:
    """Return default settings if the file does not exist."""
    p = Path(path)
    if not p.exists():
        return Settings()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return Settings.model_validate(data)
