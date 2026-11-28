"""Client-side rate limiter: per-model request and token buckets (design §9.6).

LangChain's `InMemoryRateLimiter` only limits requests per second. Free tiers also limit
tokens per minute (Groq: 8K, input + output), so every `provider:model` gets two buckets.
A request first takes its *estimated* tokens (input + max_tokens); once the response
arrives the reservation is corrected with the real usage.

Clock and sleep are injected so tests never wait for real.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from devteam.settings import RateLimit

Clock = Callable[[], float]
Sleep = Callable[[float], None]


class TokenBucket:
    """Holds up to `capacity` units and refills `capacity` units per `period_s` seconds."""

    def __init__(self, capacity: int, period_s: float, now: float) -> None:
        self.capacity = float(capacity)
        self.rate = capacity / period_s
        self.level = float(capacity)
        self.updated = now

    def refill(self, now: float) -> None:
        self.level = min(self.capacity, self.level + (now - self.updated) * self.rate)
        self.updated = now

    def wait_time(self, amount: float) -> float:
        # A request larger than the bucket could never fit; it waits for a full bucket.
        need = min(amount, self.capacity)
        return max(0.0, (need - self.level) / self.rate)

    def take(self, amount: float) -> None:
        self.level -= min(amount, self.capacity)

    def give_back(self, amount: float) -> None:
        # A negative amount is debt: the call used more than reserved, later calls wait longer.
        self.level = min(self.capacity, self.level + amount)


@dataclass(frozen=True)
class Reservation:
    key: str
    tokens: int


@dataclass
class _Buckets:
    requests: TokenBucket | None
    tokens: TokenBucket | None


class RateLimiter:
    """Thread-safe: Developer and QA run in parallel graph branches."""

    def __init__(
        self,
        limits: Callable[[str], RateLimit],
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = time.sleep,
    ) -> None:
        self._limits = limits
        self._clock = clock
        self._sleep = sleep
        self._buckets: dict[str, _Buckets] = {}
        self._lock = threading.Lock()

    def _get(self, key: str, now: float) -> _Buckets:
        if key not in self._buckets:
            limit = self._limits(key)
            self._buckets[key] = _Buckets(
                TokenBucket(limit.rpm, 60, now) if limit.rpm else None,
                TokenBucket(limit.tpm, 60, now) if limit.tpm else None,
            )
        return self._buckets[key]

    def acquire(self, key: str, tokens: int) -> Reservation:
        """Block until one request and `tokens` tokens are available, then take them."""
        while True:
            with self._lock:
                now = self._clock()
                buckets = self._get(key, now)
                wait = 0.0
                for bucket, amount in ((buckets.requests, 1), (buckets.tokens, tokens)):
                    if bucket is not None:
                        bucket.refill(now)
                        wait = max(wait, bucket.wait_time(amount))
                if wait <= 0:
                    if buckets.requests is not None:
                        buckets.requests.take(1)
                    if buckets.tokens is not None:
                        buckets.tokens.take(tokens)
                    return Reservation(key, tokens)
            self._sleep(wait)  # outside the lock, so other models are not blocked

    def settle(self, reservation: Reservation, actual_tokens: int) -> None:
        """Correct the token bucket once the real usage is known (0 for a failed call)."""
        with self._lock:
            buckets = self._buckets.get(reservation.key)
            if buckets is not None and buckets.tokens is not None:
                buckets.tokens.refill(self._clock())
                reserved = min(reservation.tokens, buckets.tokens.capacity)
                buckets.tokens.give_back(reserved - actual_tokens)
