"""Request/token buckets (design §9.6). A fake clock: nothing really sleeps."""

from __future__ import annotations

import pytest

from devteam.llm.rate_limit import RateLimiter
from devteam.settings import RateLimit


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def limiter(clock: FakeClock, **limits: RateLimit) -> RateLimiter:
    return RateLimiter(lambda key: limits.get(key, RateLimit()), clock=clock, sleep=clock.sleep)


def test_request_bucket_waits_for_a_refill() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(rpm=2))
    rl.acquire("m", 0)
    rl.acquire("m", 0)
    assert clock.sleeps == []
    rl.acquire("m", 0)  # one request refills every 30 s at 2 rpm
    assert clock.sleeps == [pytest.approx(30)]


def test_token_bucket_waits_for_the_missing_tokens() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(tpm=6000))  # 100 tokens/s
    rl.acquire("m", 5000)
    rl.acquire("m", 3000)  # 1000 left, 2000 missing
    assert clock.sleeps == [pytest.approx(20)]


def test_refill_over_time_needs_no_wait() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(rpm=1, tpm=6000))
    rl.acquire("m", 6000)
    clock.now += 60
    rl.acquire("m", 6000)
    assert clock.sleeps == []


def test_settle_gives_back_the_unused_estimate() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(tpm=6000))
    reservation = rl.acquire("m", 5000)  # estimate: input + max_tokens
    rl.settle(reservation, 1000)  # real usage was much lower
    rl.acquire("m", 5000)
    assert clock.sleeps == []


def test_settle_turns_extra_usage_into_debt() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(tpm=6000))
    reservation = rl.acquire("m", 1000)
    rl.settle(reservation, 7000)  # used more than estimated: bucket at -1000
    rl.acquire("m", 1000)
    assert clock.sleeps == [pytest.approx(20)]


def test_failed_call_refunds_all_tokens() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(tpm=6000))
    rl.settle(rl.acquire("m", 6000), 0)
    rl.acquire("m", 6000)
    assert clock.sleeps == []


def test_request_larger_than_the_bucket_waits_for_a_full_bucket() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(tpm=6000))
    rl.acquire("m", 20_000)  # full bucket: allowed, empties it
    rl.acquire("m", 20_000)
    assert clock.sleeps == [pytest.approx(60)]


def test_models_without_limits_and_other_models_are_independent() -> None:
    clock = FakeClock()
    rl = limiter(clock, m=RateLimit(rpm=1))
    rl.acquire("m", 0)
    for _ in range(100):
        rl.acquire("unlimited", 10**6)
    assert clock.sleeps == []
