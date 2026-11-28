"""Prompts tab (design §10.2): the full prompt and answer of every LLM call of a run.

Built from the call log in `runs/<run_id>/llm/` (`RunStore.load_llm_calls`); runs from
before the log have none, and the tab says so.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from devteam.llm.calllog import text_of
from devteam.ui.layout import format_duration, short_model

NO_LOG: Final = "No LLM log for this run (runs from before the call log have none)."
STEP_NAMES: Final = {"analyst": "Analyst", "developer_write": "Developer write",
                     "developer_fix": "Developer fix", "qa_write": "QA write",
                     "qa_fix": "QA fix"}
OUTCOME_MARKS: Final = {"accepted": "✓", "rejected": "✗ rejected", "error": "✗ error"}


@dataclass(frozen=True)
class MessageView:
    role: str  # system / user / assistant
    content: str


@dataclass(frozen=True)
class CallView:
    seq: int
    title: str  # one line, the expander label
    meta: list[str]  # model, method, tokens, times, fallbacks
    messages: list[MessageView]
    response: str  # raw answer text (tool call arguments when the answer was a tool call)
    parsed: str | None  # the parsed output as JSON
    problems: str | None  # why the answer was rejected
    error: str | None  # why no model answered
    failed: bool


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def response_text(response: Mapping[str, Any] | None) -> str:
    if not response:
        return ""
    content = str(response.get("content") or "")
    if content.startswith('[{"type"'):  # content blocks stored as JSON (Gemini)
        with contextlib.suppress(ValueError):
            content = text_of(json.loads(content))
    calls = response.get("tool_calls") or []
    if calls and not content.strip():
        return "\n\n".join(f"{c.get('name')}:\n{_json(c.get('args'))}" for c in calls)
    return content


def call_title(call: Mapping[str, Any]) -> str:
    node = str(call.get("node", ""))
    parts = [f"#{call.get('seq', '?')}", STEP_NAMES.get(node, node)]
    if call.get("call") == "repair":
        parts.append("repair")
    parts.append(short_model(str(call["model"])) if call.get("model") else "no model")
    tokens = int(call.get("input_tokens") or 0) + int(call.get("output_tokens") or 0)
    parts.append(f"{tokens:,} tokens")
    parts.append(format_duration(float(call.get("duration_s") or 0)))
    parts.append(OUTCOME_MARKS.get(str(call.get("outcome")), str(call.get("outcome", ""))))
    return " · ".join(parts)


def call_meta(call: Mapping[str, Any]) -> list[str]:
    lines = [
        f"Model: {call.get('model') or '-'} ({call.get('structured_method') or '-'}), "
        f"schema {call.get('schema', '-')}",
        f"Tokens: {int(call.get('input_tokens') or 0):,} in, "
        f"{int(call.get('output_tokens') or 0):,} out",
    ]
    timing = f"Time: {format_duration(float(call.get('duration_s') or 0))}"
    if call.get("latency_s") is not None:
        timing += f" (model answered in {format_duration(float(call['latency_s']))})"
    lines.append(timing)
    if call.get("attempt"):
        lines.append(f"Fix rounds before this call: {call['attempt']}")
    for f in call.get("fallbacks") or []:
        lines.append(f"Tried first: {f.get('model')}: {f.get('outcome')}, {f.get('reason')}")
    return lines


def call_views(calls: Sequence[Mapping[str, Any]]) -> list[CallView]:
    views = []
    for call in calls:
        parsed = call.get("parsed")
        views.append(CallView(
            seq=int(call.get("seq") or 0),
            title=call_title(call),
            meta=call_meta(call),
            messages=[MessageView(str(m.get("role", "")), str(m.get("content", "")))
                      for m in call.get("messages") or []],
            response=response_text(call.get("response")),
            parsed=_json(parsed) if parsed is not None else None,
            problems=call.get("problems") or None,
            error=call.get("error") or None,
            failed=call.get("outcome") != "accepted",
        ))
    return views
