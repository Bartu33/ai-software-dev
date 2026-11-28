"""Log of every LLM call of a run: `runs/<run_id>/llm/<seq>-<node>.json` (design §11).

One record per chain call of an agent (the first answer and the repair call are two
records): node, role, the model that answered and the models tried before it, the
structured output method, the messages sent, the raw answer, the parsed output or the
problems / error, tokens and times. The Streamlit Prompts tab and `devteam show --llm`
read these files.

Secrets never reach the files: request headers are not recorded, and before a record is
written every configured API key value, and anything shaped like a provider key, is
replaced with `***`. Writing is best effort: a failed write is logged and the run goes on.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, SecretStr

from devteam.llm.factory import Attempt, ChainResult
from devteam.settings import ApiKeys
from devteam.store import RunStore

log = logging.getLogger(__name__)

MASK = "***"
# Key shapes of the supported providers (Groq, NVIDIA, OpenAI-style, Google, Anthropic,
# LangSmith), in case a key that is not in ApiKeys shows up in an error text.
KEY_PATTERN = re.compile(
    r"\b(?:gsk_|nvapi-|sk-ant-|sk-|AIza|lsv2_)[A-Za-z0-9_\-]{16,}"
)
MIN_SECRET_LEN = 6  # shorter values would mask ordinary words

CallKind = Literal["first", "repair"]
Outcome = Literal["accepted", "rejected", "error"]


def secret_values(keys: ApiKeys) -> list[str]:
    values = []
    for name in type(keys).model_fields:
        value = getattr(keys, name)
        if isinstance(value, SecretStr) and len(value.get_secret_value()) >= MIN_SECRET_LEN:
            values.append(value.get_secret_value())
    return values


def redact(text: str, secrets: Iterable[str]) -> str:
    # longest first, so a key that contains another one is masked as a whole
    for secret in sorted(set(secrets), key=len, reverse=True):
        text = text.replace(secret, MASK)
    return KEY_PATTERN.sub(MASK, text)


# --- serializing LangChain objects ---------------------------------------------------

_ROLES = {"system": "system", "human": "user", "ai": "assistant", "tool": "tool"}


def text_of(value: Any) -> str:
    """Message content as text. Some providers (Gemini) answer with a list of content
    blocks; their text parts are joined, anything else is kept as JSON."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and all(
            isinstance(b, dict) and b.get("type") == "text" for b in value):
        return "".join(str(b.get("text", "")) for b in value)
    return json.dumps(value, ensure_ascii=False, default=str)


def message_dicts(messages: Sequence[Any]) -> list[dict[str, str]]:
    return [{"role": _ROLES.get(str(getattr(m, "type", "")), str(getattr(m, "type", "?"))),
             "content": text_of(getattr(m, "content", m))}
            for m in messages]


def response_dict(value: Any) -> dict[str, Any] | None:
    """The raw answer: text, tool calls and the finish reason. Response metadata is left
    out on purpose: it is provider specific and may carry request details."""
    raw = value.get("raw") if isinstance(value, dict) else value
    if raw is None:
        return None
    meta = getattr(raw, "response_metadata", None)
    meta = meta if isinstance(meta, dict) else {}
    return {
        "content": text_of(getattr(raw, "content", raw)),
        "tool_calls": [{"name": c.get("name"), "args": c.get("args")}
                       for c in getattr(raw, "tool_calls", None) or []],
        "finish_reason": meta.get("finish_reason") or meta.get("stop_reason"),
    }


def parsed_value(value: Any) -> Any:
    parsed = value.get("parsed") if isinstance(value, dict) else None
    if isinstance(parsed, BaseModel):
        return parsed.model_dump(mode="json")
    return parsed


def attempt_dicts(attempts: Sequence[Attempt]) -> list[dict[str, Any]]:
    return [{"model": a.model, "outcome": a.outcome, "reason": a.reason,
             "transient": a.transient} for a in attempts]


# --- the log -------------------------------------------------------------------------


@dataclass(frozen=True)
class CallInfo:
    """What the agent knows about a call besides the chain's result."""

    run_id: str
    node: str  # graph node: analyst, developer_write, developer_fix, qa_write, qa_fix
    role: str
    call: CallKind
    attempt: int  # fix rounds finished before the call (state["attempt"])
    schema: str
    messages: Sequence[Any]
    duration_s: float  # wall time of the chain call: retries and fallbacks included


class CallLog:
    def __init__(self, store: RunStore, secrets: Iterable[str] = ()) -> None:
        self.store = store
        self.secrets = list(secrets)

    @classmethod
    def for_runs(cls, runs_dir: str, keys: ApiKeys) -> CallLog:
        return cls(RunStore(runs_dir), secret_values(keys))

    def record(self, info: CallInfo, *, result: ChainResult | None = None,
               problems: str = "", error: BaseException | None = None) -> None:
        """Log one call: `result` when a model answered, else `error`."""
        try:
            self.store.write_llm_call(info.run_id, self.build(
                info, result=result, problems=problems, error=error))
        except Exception:  # the log must never stop a run
            log.warning("could not write the LLM call log of run %s", info.run_id,
                        exc_info=True)

    def build(self, info: CallInfo, *, result: ChainResult | None, problems: str,
              error: BaseException | None) -> dict[str, Any]:
        outcome: Outcome = "error" if result is None else "rejected" if problems else "accepted"
        spec = result.spec if result is not None else None
        attempts = result.attempts if result is not None else getattr(error, "attempts", [])
        record: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "run_id": info.run_id,
            "node": info.node,
            "role": info.role,
            "call": info.call,
            "attempt": info.attempt,
            "schema": info.schema,
            "model": spec.key if spec else None,
            "provider": spec.provider if spec else None,
            "structured_method": spec.structured_method if spec else None,
            "fallbacks": attempt_dicts(attempts),
            "outcome": outcome,
            "messages": message_dicts(info.messages),
            "response": response_dict(result.value) if result is not None else None,
            "parsed": parsed_value(result.value) if result is not None else None,
            "problems": problems or None,
            "error": f"{type(error).__name__}: {error}" if error is not None else None,
            "input_tokens": result.usage["input_tokens"] if result is not None else 0,
            "output_tokens": result.usage["output_tokens"] if result is not None else 0,
            "latency_s": round(result.usage["latency_s"], 3) if result is not None else None,
            "duration_s": round(info.duration_s, 3),
        }
        # redact the serialized text, so no field (messages, answer, error) can leak a key
        text = redact(json.dumps(record, ensure_ascii=False, default=str), self.secrets)
        cleaned: dict[str, Any] = json.loads(text)
        return cleaned
