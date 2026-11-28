"""Daily quota tracking in SQLite (design §9.6)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from devteam.llm.quota import DailyUsage, QuotaTracker
from devteam.settings import ModelSpec, RateLimit

LIMITS = {
    "groq:a": RateLimit(rpd=10),
    "groq:b": RateLimit(tpd=1000),
}


def spec(model: str) -> ModelSpec:
    return ModelSpec(provider="groq", model=model, family=model)


def tracker(path: Path, day: list[date]) -> QuotaTracker:
    return QuotaTracker(
        path / "quota.sqlite",
        lambda key: LIMITS.get(key, RateLimit()),
        margin=0.9,
        today=lambda: day[0],
    )


def test_usage_is_summed_per_model_and_day(tmp_path: Path) -> None:
    day = [date(2026, 11, 28)]
    q = tracker(tmp_path, day)
    q.record("groq", "a", tokens=100)
    q.record("groq", "a", tokens=50)
    q.record("groq", "b", tokens=7)
    assert q.used("groq", "a") == DailyUsage(requests=2, tokens=150)
    assert q.used("groq", "b") == DailyUsage(requests=1, tokens=7)
    day[0] = date(2026, 11, 29)
    assert q.used("groq", "a") == DailyUsage()
    assert q.used("groq", "a", date(2026, 11, 28)).tokens == 150


def test_usage_survives_a_new_tracker(tmp_path: Path) -> None:
    day = [date(2026, 11, 28)]
    tracker(tmp_path, day).record("groq", "a", tokens=5)
    assert tracker(tmp_path, day).used("groq", "a") == DailyUsage(1, 5)


def test_model_near_its_daily_limit_goes_last(tmp_path: Path) -> None:
    day = [date(2026, 11, 28)]
    q = tracker(tmp_path, day)
    chain = [spec("a"), spec("b"), spec("c")]
    for _ in range(8):
        q.record("groq", "a")
    assert [s.model for s in q.order(chain)] == ["a", "b", "c"]  # 8 < 0.9 * 10
    q.record("groq", "a")
    assert q.near_limit(chain[0])
    assert [s.model for s in q.order(chain)] == ["b", "c", "a"]


def test_token_limit_counts_too_and_a_new_day_resets(tmp_path: Path) -> None:
    day = [date(2026, 11, 28)]
    q = tracker(tmp_path, day)
    chain = [spec("a"), spec("b"), spec("c")]
    q.record("groq", "b", tokens=900)
    q.record("groq", "a", requests=9)
    assert [s.model for s in q.order(chain)] == ["c", "a", "b"]  # both near, order kept
    day[0] = date(2026, 11, 29)
    assert [s.model for s in q.order(chain)] == ["a", "b", "c"]


def test_models_without_daily_limits_are_never_near(tmp_path: Path) -> None:
    q = tracker(tmp_path, [date(2026, 11, 28)])
    q.record("groq", "c", requests=10**6, tokens=10**9)
    assert not q.near_limit(spec("c"))
