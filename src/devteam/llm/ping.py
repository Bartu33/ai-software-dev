"""Provider smoke test (Phase 0 exit criterion: a test request to every provider returns).

    python -m devteam.llm.ping

Sends one short request to every provider whose API key is set and prints a table.
Providers without a key are SKIPPED. The exit code is 1 if any configured provider
fails. This is a connectivity check only; the real model factory comes in Phase 3.
"""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import SecretStr

from devteam.settings import ApiKeys, load_api_keys

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"  # OpenAI-compatible (design §9.7)

# provider -> model used for the ping (provider ids as in config.yaml, design §13)
PING_MODELS: dict[str, str] = {
    "groq": "openai/gpt-oss-20b",
    "mistralai": "codestral-latest",
    "nvidia": "nvidia/nemotron-3.5-lightning-30b-a3b",
    "google_genai": "gemini-3.5-flash-lite",
    "deepseek": "deepseek-flash",  # the only flash model listed by GET /models
}

PROMPT = "Reply with the single word OK"
MAX_TOKENS = 64  # small, but leaves room for reasoning models to answer at all
TIMEOUT_S = 30.0
MAX_ERROR_CHARS = 120

Status = Literal["OK", "FAIL", "SKIPPED"]


class ChatModel(Protocol):
    def invoke(self, input: str) -> Any: ...


Builder = Callable[[str, str, SecretStr], ChatModel]


@dataclass(frozen=True)
class PingResult:
    provider: str
    model: str
    status: Status
    seconds: float | None = None
    error: str = ""


def provider_key(keys: ApiKeys, provider: str) -> SecretStr | None:
    return {
        "groq": keys.groq_api_key,
        "mistralai": keys.mistral_api_key,
        "nvidia": keys.nvidia_api_key,
        "google_genai": keys.google_api_key,
        "deepseek": keys.deepseek_api_key,
    }[provider]


def build_model(provider: str, model: str, api_key: SecretStr) -> ChatModel:
    from langchain.chat_models import init_chat_model  # slow import, only when pinging

    # max_retries=0: one request per provider; retries are handled by us from Phase 3 (§9.6).
    kwargs: dict[str, Any] = {
        "api_key": api_key.get_secret_value(),
        "max_tokens": MAX_TOKENS,
        "max_retries": 0,
        "timeout": TIMEOUT_S,
    }
    chat: ChatModel
    if provider == "nvidia":
        chat = init_chat_model(model, model_provider="openai", base_url=NVIDIA_BASE_URL, **kwargs)
    else:
        chat = init_chat_model(f"{provider}:{model}", **kwargs)
    return chat


def short_error(exc: BaseException, secret: SecretStr | None = None) -> str:
    lines = str(exc).strip().splitlines()
    text = f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__
    # Provider errors bury the reason in a JSON body after the URL; show the reason itself.
    message = re.search(r'"message"\s*:\s*"([^"]+)"', text)
    if message:
        status = re.search(r"\b([45]\d\d)\b", text)
        code = f"{status.group(1)} " if status else ""
        text = f"{type(exc).__name__}: {code}{message.group(1)}"
    if secret is not None and secret.get_secret_value():
        text = text.replace(secret.get_secret_value(), "***")  # never print a key
    return text if len(text) <= MAX_ERROR_CHARS else text[: MAX_ERROR_CHARS - 3] + "..."


def ping_one(
    provider: str,
    model: str,
    api_key: SecretStr | None,
    build: Builder = build_model,
    clock: Callable[[], float] = time.perf_counter,
) -> PingResult:
    if api_key is None:
        return PingResult(provider, model, "SKIPPED", error="API key not set")
    start = clock()
    try:
        build(provider, model, api_key).invoke(PROMPT)
    except Exception as exc:
        return PingResult(provider, model, "FAIL", clock() - start, short_error(exc, api_key))
    return PingResult(provider, model, "OK", clock() - start)


def ping_all(
    keys: ApiKeys,
    build: Builder = build_model,
    clock: Callable[[], float] = time.perf_counter,
) -> list[PingResult]:
    return [
        ping_one(provider, model, provider_key(keys, provider), build, clock)
        for provider, model in PING_MODELS.items()
    ]


def format_table(results: Sequence[PingResult]) -> str:
    header = ["provider", "model", "status", "time", "error"]
    rows = [
        [r.provider, r.model, r.status, "-" if r.seconds is None else f"{r.seconds:.2f}s", r.error]
        for r in results
    ]
    table = [header, ["-" * len(h) for h in header], *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in table
    )


def exit_code(results: Sequence[PingResult]) -> int:
    return 1 if any(r.status == "FAIL" for r in results) else 0


def main() -> int:
    results = ping_all(load_api_keys(), build_model)
    print(format_table(results))
    if all(r.status == "SKIPPED" for r in results):
        print("\nNo API keys set. Copy .env.example to .env and fill in your keys.")
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
