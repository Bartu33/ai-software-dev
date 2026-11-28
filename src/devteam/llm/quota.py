"""Daily quota tracking per provider/model in SQLite (design §9.6, §11).

Free tiers also have daily limits (Groq: 1K requests, Gemini Flash-Lite: 500). Usage is
counted per UTC day in `runs/quota.sqlite`, so it survives across runs and processes.
A model close to its daily limit is moved to the end of its chain for the rest of the day.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from devteam.settings import ModelSpec, RateLimit


def utc_today() -> date:
    return datetime.now(UTC).date()


@dataclass(frozen=True)
class DailyUsage:
    requests: int = 0
    tokens: int = 0


_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
    day TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, provider, model)
)
"""


class QuotaTracker:
    def __init__(
        self,
        path: str | Path,
        limits: Callable[[str], RateLimit],
        *,
        margin: float = 0.9,
        today: Callable[[], date] = utc_today,
    ) -> None:
        self.path = Path(path)
        self._limits = limits
        self._margin = margin
        self._today = today
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        # One short-lived connection per operation: safe across threads and processes.
        return sqlite3.connect(self.path, timeout=10)

    def record(self, provider: str, model: str, *, requests: int = 1, tokens: int = 0) -> None:
        with self._lock, closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO usage (day, provider, model, requests, tokens) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (day, provider, model) DO UPDATE SET"
                " requests = requests + excluded.requests, tokens = tokens + excluded.tokens",
                (self._today().isoformat(), provider, model, requests, tokens),
            )

    def used(self, provider: str, model: str, day: date | None = None) -> DailyUsage:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT requests, tokens FROM usage WHERE day = ? AND provider = ? AND model = ?",
                ((day or self._today()).isoformat(), provider, model),
            ).fetchone()
        return DailyUsage(*row) if row else DailyUsage()

    def near_limit(self, spec: ModelSpec) -> bool:
        limit = self._limits(spec.key)
        usage = self.used(spec.provider, spec.model)
        return any(
            cap is not None and used >= cap * self._margin
            for used, cap in ((usage.requests, limit.rpd), (usage.tokens, limit.tpd))
        )

    def order(self, specs: Sequence[ModelSpec]) -> list[ModelSpec]:
        """Same order, except models near their daily limit go last (still usable)."""
        near = {spec.key for spec in specs if self.near_limit(spec)}
        return [s for s in specs if s.key not in near] + [s for s in specs if s.key in near]
