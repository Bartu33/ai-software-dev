"""History page (design §10.2): past runs as a table, from the same run.json files that
`devteam history` lists (`RunStore.list_runs`, newest first)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from devteam.ui.layout import format_duration, one_line, short_model

ALL: Final = "all"
REQUEST_LIMIT: Final = 80


@dataclass(frozen=True)
class HistoryRow:
    run_id: str
    created: str  # local time, "2026-11-28 17:08"
    request: str
    status: str
    rounds: int
    tokens: int
    duration: str
    models: str

    def as_dict(self) -> dict[str, Any]:
        # the long request after the short columns, so they stay in view on narrow screens
        return {"Run": self.run_id, "Created": self.created, "Status": self.status,
                "Rounds": self.rounds, "Tokens": self.tokens, "Time": self.duration,
                "Request": self.request, "Models": self.models}


def _time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def created_text(meta: Mapping[str, Any]) -> str:
    created = _time(meta.get("created"))
    return created.astimezone().strftime("%Y-%m-%d %H:%M") if created else ""


def duration_text(meta: Mapping[str, Any]) -> str:
    """The stored run time; older runs have none, so the span between the first and the
    last write of run.json stands in (it includes a wait for the spec approval)."""
    if meta.get("duration_s") is not None:
        return format_duration(float(meta["duration_s"]))
    start, end = _time(meta.get("created")), _time(meta.get("updated"))
    if start is None or end is None:
        return ""
    return format_duration(max(0.0, (end - start).total_seconds()))


def models_text(meta: Mapping[str, Any]) -> str:
    models: Mapping[str, Sequence[str]] = meta.get("models") or {}
    return ", ".join(dict.fromkeys(short_model(m) for names in models.values() for m in names))


def row(meta: Mapping[str, Any]) -> HistoryRow:
    return HistoryRow(
        run_id=str(meta.get("run_id", "")),
        created=created_text(meta),
        request=one_line(str(meta.get("request", "")), REQUEST_LIMIT),
        status=str(meta.get("status", "")),
        rounds=int(meta.get("attempts") or 0),
        tokens=int(meta.get("tokens") or 0),
        duration=duration_text(meta),
        models=models_text(meta),
    )


def statuses(runs: Sequence[Mapping[str, Any]]) -> list[str]:
    """Filter choices: "all", then every status that occurs, in a stable order."""
    return [ALL, *sorted({str(m.get("status", "")) for m in runs if m.get("status")})]


def rows(runs: Sequence[Mapping[str, Any]], status: str = ALL) -> list[HistoryRow]:
    return [row(m) for m in runs if status == ALL or m.get("status") == status]
