"""Per-run token counter and budget (design §9.6)."""

from __future__ import annotations

import pytest

from devteam.llm.usage import BudgetExceeded, UsageCounter


def test_totals_and_entries() -> None:
    usage = UsageCounter(budget=1000)
    entry = usage.record("analyst", "groq:a", 100, 20, 0.5)
    usage.record("qa", "groq:b", 30, 40, 1.0)
    assert entry == {
        "node": "analyst",
        "model": "groq:a",
        "input_tokens": 100,
        "output_tokens": 20,
        "latency_s": 0.5,
    }
    assert usage.total_tokens == 190
    assert [e["node"] for e in usage.entries] == ["analyst", "qa"]


def test_budget_is_exceeded_only_above_the_limit() -> None:
    usage = UsageCounter(budget=100)
    usage.record("developer", "m", 60, 40, 0.1)
    usage.check()  # exactly at the budget is fine
    assert not usage.exceeded
    usage.record("developer", "m", 1, 0, 0.1)
    assert usage.exceeded
    with pytest.raises(BudgetExceeded) as info:
        usage.check()
    assert info.value.status == "aborted"
    assert (info.value.used, info.value.budget) == (101, 100)
