"""Event creation. The CLI and Streamlit render the same event stream (design §3.2)."""

from __future__ import annotations

import time
from typing import Any, Literal

from devteam.state import Event


def event(
    node: str,
    kind: Literal["start", "end", "info", "error"],
    message: str,
    data: dict[str, Any] | None = None,
) -> Event:
    return Event(ts=time.time(), node=node, kind=kind, message=message, data=data)
