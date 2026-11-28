"""Summary printed by the developer smoke command (no run, no network)."""

from __future__ import annotations

from devteam.agents.smoke import models_by_role, summary
from devteam.state import Usage


def _u(node: str, model: str) -> Usage:
    return Usage(node=node, model=model, input_tokens=10, output_tokens=5, latency_s=1.0)


def test_summary_lists_models_per_role_and_total_tokens() -> None:
    usage = [_u("analyst", "groq:a"), _u("developer", "deepseek:d"), _u("developer", "groq:b"),
             _u("developer", "deepseek:d")]
    assert models_by_role(usage) == {"analyst": ["groq:a"], "developer": ["deepseek:d", "groq:b"]}
    text = summary({"status": "aborted", "outcome_reason": "budget_exceeded", "attempt": 1,
                    "usage": usage, "aborts": [{"node": "qa_write", "message": "boom"}],
                    "final": {"label": "not verified"}}, 12.34)
    assert "status:    aborted" in text
    assert "aborted:   qa_write: boom" in text
    assert "developer: deepseek:d, groq:b" in text
    assert "tokens:    60 in 4 calls" in text
    assert "time:      12.3s" in text
