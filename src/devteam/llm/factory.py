"""Model factory and per-role fallback chains (design §9.4, §9.6, §9.7).

`build` turns one `ModelSpec` into a LangChain chat model. `ModelFactory.structured`
returns a `ModelChain` that walks a role's chain at call time:

- models whose provider has no API key are left out (with a warning);
- models near their daily limit go to the end of the chain (`quota.py`);
- a model of a family the partner role (Developer <-> QA) used or reserved in this run is
  skipped (`RunContext`);
- every request passes the per-model request/token buckets (`rate_limit.py`);
- 429 and transient errors are retried with `tenacity` (honoring `retry-after`), at most
  `llm.max_tries` times, then the next model is tried;
- the run's token budget is checked before and after every call (`usage.py`).

A factory can pin a role to one model (`ModelFactory.pinned`, used by the tournament):
the role's chain is then that model alone, with no fallback.

The chain is walked by hand instead of with LangChain's `with_fallbacks`, because the
order (daily quota) and the family rule depend on what happened earlier in the run.
"""

from __future__ import annotations

import importlib
import json
import logging
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, SecretStr
from tenacity import RetryCallState, Retrying, retry_if_exception, stop_after_attempt
from tenacity.wait import wait_exponential

from devteam.llm.ping import short_error
from devteam.llm.quota import QuotaTracker
from devteam.llm.rate_limit import Clock, RateLimiter, Sleep
from devteam.llm.usage import BudgetExceeded, UsageCounter
from devteam.settings import ApiKeys, ModelSpec, Role, Settings
from devteam.state import Usage

log = logging.getLogger(__name__)

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"  # OpenAI-compatible endpoint

# Developer and QA must not share a model family in a run (§9.1, §9.4).
PARTNER_ROLE: dict[Role, Role] = {"developer": "qa", "qa": "developer"}

RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
CHARS_PER_TOKEN = 3  # rough and on the safe side: code and Turkish text tokenize densely


class Invokable(Protocol):
    def invoke(self, input: Any) -> Any: ...


class ChatModel(Protocol):
    def invoke(self, input: Any) -> Any: ...

    def with_structured_output(
        self, schema: Any, *, include_raw: bool = False, **kwargs: Any
    ) -> Invokable: ...


ChatInit = Callable[..., ChatModel]


# The parallel branches (developer_write and qa_write) build their first models in two
# threads at the same time, and LangChain imports the provider package lazily while
# building. Two threads importing the same packages at once can deadlock in the import
# system (`_DeadlockError`), so building a model is serialized. Building is cheap; the
# requests themselves still run in parallel.
_BUILD_LOCK = threading.RLock()

# Integration package per provider, imported up front by `preload_providers`.
PROVIDER_MODULES: dict[str, str] = {
    "groq": "langchain_groq",
    "mistralai": "langchain_mistralai",
    "nvidia": "langchain_openai",
    "google_genai": "langchain_google_genai",
    "deepseek": "langchain_deepseek",
    "anthropic": "langchain_anthropic",
}


def preload_providers(providers: Iterable[str]) -> list[str]:
    """Import the integration packages of `providers` now, in the calling thread, so no
    worker thread has to import them later. Returns the modules that could not be
    imported (a missing optional package only matters if that provider is used)."""
    failed = []
    with _BUILD_LOCK:
        for module in ["langchain.chat_models", *sorted({PROVIDER_MODULES[p] for p in providers
                                                          if p in PROVIDER_MODULES})]:
            try:
                importlib.import_module(module)
            except ImportError:
                failed.append(module)
    return failed


def init_chat_model(model: str, **kwargs: Any) -> ChatModel:
    from langchain.chat_models import init_chat_model as _init  # slow import, only when used

    chat: ChatModel = _init(model, **kwargs)
    return chat


def temperature_for(spec: ModelSpec, *, fix_mode: bool = False) -> float | None:
    """The temperature to send, or `None` to send none (always `None` for Anthropic)."""
    if spec.provider == "anthropic" or not spec.supports_temperature:
        return None
    if fix_mode and spec.fix_temperature is not None:
        return spec.fix_temperature
    return spec.temperature


def build(
    spec: ModelSpec,
    api_key: SecretStr,
    *,
    fix_mode: bool = False,
    max_tokens: int | None = None,
    timeout_s: float = 120,
    init: ChatInit = init_chat_model,
) -> ChatModel:
    # max_retries=0: the SDK must not retry on its own, our retry layer does (§9.6).
    kwargs: dict[str, Any] = {
        "api_key": api_key.get_secret_value(),
        "max_tokens": max_tokens or spec.max_tokens,
        "max_retries": 0,
        "timeout": timeout_s,
    }
    temperature = temperature_for(spec, fix_mode=fix_mode)
    if temperature is not None:
        kwargs["temperature"] = temperature
    if spec.provider == "nvidia":
        return init(spec.model, model_provider="openai", base_url=NVIDIA_BASE_URL, **kwargs)
    return init(spec.key, **kwargs)


# --- error classification -----------------------------------------------------------


def _causes(exc: BaseException) -> Iterator[BaseException]:
    # LangChain integrations often wrap the SDK error; the status code sits on the cause.
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(seen) < 6:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def status_code(exc: BaseException) -> int | None:
    for err in _causes(exc):
        response = getattr(err, "response", None)
        for value in (
            getattr(err, "status_code", None),
            getattr(err, "code", None),
            getattr(response, "status_code", None),
        ):
            if isinstance(value, int) and not isinstance(value, bool) and 100 <= value <= 599:
                return value
    text = str(exc)
    if "RESOURCE_EXHAUSTED" in text or re.search(r"\b429\b", text):
        return 429
    return None


def retry_after(exc: BaseException) -> float | None:
    """Seconds the provider asked us to wait, if it said so."""
    for err in _causes(exc):
        headers = getattr(getattr(err, "response", None), "headers", None)
        if headers is None:
            continue
        for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
            value = headers.get(name)
            if value is None:
                continue
            try:
                return max(0.0, float(value) * scale)
            except (TypeError, ValueError):
                pass  # HTTP-date form: fall back to exponential backoff
    # Gemini puts it in the error details instead: 'retryDelay': '30s'
    match = re.search(r"retry_?delay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", str(exc), re.I)
    return float(match.group(1)) if match else None


def is_transient(exc: BaseException) -> bool:
    """429, 5xx, timeouts and connection errors: worth another try on the same model."""
    if isinstance(exc, BudgetExceeded):
        return False
    # Groq answers a request larger than a per-minute limit (e.g. max_tokens above the
    # output tokens/min) with 429 "Request too large": waiting never makes it fit.
    if "Request too large" in str(exc):
        return False
    code = status_code(exc)
    if code is not None:
        return code in RETRYABLE_STATUS
    return any(
        isinstance(err, TimeoutError | ConnectionError)
        or "Timeout" in type(err).__name__
        or "Connection" in type(err).__name__
        for err in _causes(exc)
    )


# --- token accounting ----------------------------------------------------------------


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if hasattr(value, "to_string"):  # PromptValue
        return str(value.to_string())
    content = getattr(value, "content", None)
    if content is not None:  # BaseMessage; content may be a list of blocks
        return content if isinstance(content, str) else str(content)
    if isinstance(value, dict):
        return str(value.get("content", ""))
    if isinstance(value, Sequence):
        return "\n".join(_text(item) for item in value)
    return str(value)


def estimate_tokens(input: Any) -> int:
    return math.ceil(len(_text(input)) / CHARS_PER_TOKEN)


def token_usage(output: Any) -> tuple[int, int] | None:
    """(input, output) tokens reported by the provider; `include_raw` dicts are unwrapped."""
    message = output.get("raw") if isinstance(output, dict) else output
    meta = getattr(message, "usage_metadata", None)
    if not isinstance(meta, dict):
        return None
    return int(meta.get("input_tokens") or 0), int(meta.get("output_tokens") or 0)


# --- run context and results ---------------------------------------------------------


INVALID_OUTPUT = "invalid output after the repair call"  # a model dropped by agents.base


class RunContext:
    """State shared by the calls of one run: token budget and the families in use.

    Per role, a family is either *used* (a call with it succeeded) or *reserved* (a call
    with it is in flight). The partner check looks at both, so parallel Developer and QA
    branches cannot pick the same family at the same moment; a failed call releases its
    reservation, so a family the role never really used does not block the partner.
    """

    def __init__(self, budget: int) -> None:
        self.usage = UsageCounter(budget)
        self._used: dict[Role, set[str]] = {}
        self._reserved: dict[Role, Counter[str]] = {}
        self._lock = threading.Lock()

    def reserve_family(self, role: Role, family: str) -> bool:
        """Reserve `family` for `role`, unless the partner role uses or reserved it."""
        with self._lock:
            partner = PARTNER_ROLE.get(role)
            if partner is not None and (
                family in self._used.get(partner, set())
                or self._reserved.get(partner, Counter())[family] > 0
            ):
                return False
            self._reserved.setdefault(role, Counter())[family] += 1
            return True

    def release_family(self, role: Role, family: str, *, used: bool) -> None:
        """End a reservation; `used=True` keeps the family for the rest of the run."""
        with self._lock:
            reserved = self._reserved.setdefault(role, Counter())
            reserved[family] -= 1
            if reserved[family] <= 0:
                del reserved[family]
            if used:
                self._used.setdefault(role, set()).add(family)

    def mark_used(self, role: Role, family: str) -> None:
        """Record a family used earlier in the run (rebuilding the context after a restart)."""
        with self._lock:
            self._used.setdefault(role, set()).add(family)

    def forget_family(self, role: Role, family: str) -> None:
        """Undo a *used* mark: the role dropped the model whose answers stayed invalid, so the
        family did not produce anything the run keeps (agents.base, design §9.8)."""
        with self._lock:
            self._used.get(role, set()).discard(family)

    def families(self, role: Role) -> set[str]:
        """Families used or reserved by `role` in this run."""
        with self._lock:
            return set(self._used.get(role, set())) | set(self._reserved.get(role, Counter()))


@dataclass(frozen=True)
class Attempt:
    model: str
    outcome: Literal["skipped", "failed"]
    reason: str
    transient: bool = False  # 429/5xx/timeout after the retries: the model may work later


@dataclass(frozen=True)
class ChainResult:
    value: Any  # AIMessage, or the include_raw dict {"raw", "parsed", "parsing_error"}
    spec: ModelSpec
    usage: Usage
    attempts: list[Attempt] = field(default_factory=list)  # models tried before this one


class AllModelsFailed(RuntimeError):
    def __init__(self, role: Role, attempts: list[Attempt]) -> None:
        detail = "; ".join(f"{a.model}: {a.reason}" for a in attempts) or "no model has an API key"
        super().__init__(f"{role}: no model in the chain answered ({detail})")
        self.role = role
        self.attempts = attempts
        self.usage: list[Usage] = []  # calls of the agent that succeeded before this one

    @property
    def transient(self) -> bool:
        """The chain may answer later: a model hit 429/5xx/timeout, or none was tried."""
        return (any(a.transient for a in self.attempts)
                or not any(a.outcome == "failed" for a in self.attempts))


# --- factory and chain ---------------------------------------------------------------


class ModelFactory:
    def __init__(
        self,
        settings: Settings,
        keys: ApiKeys,
        *,
        limiter: RateLimiter | None = None,
        quota: QuotaTracker | None = None,
        init: ChatInit = init_chat_model,
        clock: Clock = time.monotonic,
        sleep: Sleep = time.sleep,
        pins: Mapping[Role, ModelSpec] | None = None,
    ) -> None:
        """`quota=None` disables daily tracking (tests); `from_settings` turns it on.
        `pins` replaces a role's chain with one model (see `pinned`)."""
        self.settings = settings
        self.keys = keys
        self.clock = clock
        self.sleep = sleep
        self.limiter = limiter or RateLimiter(settings.rate_limit, clock=clock, sleep=sleep)
        self.quota = quota
        self.pins: dict[Role, ModelSpec] = dict(pins or {})
        self._init = init

    @classmethod
    def from_settings(cls, settings: Settings, keys: ApiKeys) -> ModelFactory:
        quota = QuotaTracker(
            settings.llm.quota_db, settings.rate_limit, margin=settings.llm.daily_limit_margin
        )
        return cls(settings, keys, quota=quota)

    def spec_for(self, role: Role, key: str) -> ModelSpec:
        """The config entry of `provider:model`: the role's own entry if it has one, else
        the first entry of another role (its temperature and max_tokens then apply)."""
        own = [s for s in self.settings.models.get(role, []) if s.key == key]
        other = [s for specs in self.settings.models.values() for s in specs if s.key == key]
        if not own and not other:
            raise ValueError(f"model {key!r} is not in config.yaml (models)")
        return (own or other)[0]

    def pinned(self, pins: Mapping[Role, str]) -> ModelFactory:
        """A factory whose chain for each pinned role is that one model, with no fallback:
        if it fails, the call fails (`AllModelsFailed`). Rate limits and the daily quota
        are shared with this factory."""
        specs = {role: self.spec_for(role, key) for role, key in pins.items()}
        for role, spec in specs.items():
            if self.keys.for_provider(spec.provider) is None:
                raise ValueError(f"{role}: no API key for {spec.provider} ({spec.key})")
        return ModelFactory(
            self.settings,
            self.keys,
            limiter=self.limiter,
            quota=self.quota,
            init=self._init,
            clock=self.clock,
            sleep=self.sleep,
            pins={**self.pins, **specs},
        )

    def available(self, role: Role) -> list[ModelSpec]:
        """The role's chain without the models whose provider has no API key."""
        if role in self.pins:
            return [self.pins[role]]
        specs = self.settings.models.get(role, [])
        if not specs:
            raise ValueError(f"no models configured for role {role!r} (config.yaml: models)")
        usable = []
        for spec in specs:
            if self.keys.for_provider(spec.provider) is None:
                log.warning("%s: skipping %s, no API key for %s", role, spec.key, spec.provider)
            else:
                usable.append(spec)
        return usable

    def build(
        self, spec: ModelSpec, *, fix_mode: bool = False, max_tokens: int | None = None
    ) -> ChatModel:
        api_key = self.keys.for_provider(spec.provider)
        if api_key is None:
            raise ValueError(f"no API key for {spec.provider}")
        with _BUILD_LOCK:
            return build(
                spec,
                api_key,
                fix_mode=fix_mode,
                max_tokens=max_tokens,
                timeout_s=self.settings.llm.request_timeout_s,
                init=self._init,
            )

    def structured(
        self, role: Role, schema: type[BaseModel], run: RunContext, *, fix_mode: bool = False
    ) -> ModelChain:
        """Chain returning `{"raw", "parsed", "parsing_error"}`: schema errors do not raise,
        so they lead to the repair call (§9.8), not to the next model."""
        return ModelChain(self, role, self.available(role), run, schema=schema, fix_mode=fix_mode)

    def chat(
        self,
        role: Role,
        run: RunContext,
        *,
        fix_mode: bool = False,
        max_tokens: int | None = None,
    ) -> ModelChain:
        """Plain chat chain (no schema), e.g. for the live check."""
        return ModelChain(
            self, role, self.available(role), run, fix_mode=fix_mode, max_tokens=max_tokens
        )


class ModelChain:
    def __init__(
        self,
        factory: ModelFactory,
        role: Role,
        specs: list[ModelSpec],
        run: RunContext,
        *,
        schema: type[BaseModel] | None = None,
        fix_mode: bool = False,
        max_tokens: int | None = None,
    ) -> None:
        self.factory = factory
        self.role = role
        self.specs = specs
        self.run = run
        self.schema = schema
        self.fix_mode = fix_mode
        self.max_tokens = max_tokens
        self._runnables: dict[str, Invokable] = {}

    def _runnable(self, spec: ModelSpec) -> Invokable:
        with _BUILD_LOCK:  # see _BUILD_LOCK: building may import provider packages
            return self._build_runnable(spec)

    def _build_runnable(self, spec: ModelSpec) -> Invokable:
        if spec.key not in self._runnables:
            model = self.factory.build(spec, fix_mode=self.fix_mode, max_tokens=self.max_tokens)
            if self.schema is None:
                runnable: Invokable = model
            else:
                runnable = model.with_structured_output(
                    self.schema, method=spec.structured_method, include_raw=True
                )
                if spec.structured_method == "json_mode":
                    runnable = SchemaInstructions(runnable, self.schema)
            self._runnables[spec.key] = runnable
        return self._runnables[spec.key]

    def keys(self) -> list[str]:
        return [spec.key for spec in self.specs]

    def invoke(self, input: Any, *, skip: Collection[str] = ()) -> ChainResult:
        """Answer from the first model that works. `skip`: model keys the caller dropped
        because their answers stayed invalid after the repair call (agents.base)."""
        self.run.usage.check()
        quota = self.factory.quota
        attempts: list[Attempt] = []
        for spec in quota.order(self.specs) if quota is not None else self.specs:
            if spec.key in skip:
                attempts.append(Attempt(spec.key, "skipped", INVALID_OUTPUT))
                continue
            if not self.run.reserve_family(self.role, spec.family):
                reason = f"family {spec.family!r} is used by {PARTNER_ROLE[self.role]}"
                log.info("%s: skipping %s, %s", self.role, spec.key, reason)
                attempts.append(Attempt(spec.key, "skipped", reason))
                continue
            try:
                result = self._call(spec, input, attempts)
            except BaseException as exc:
                self.run.release_family(self.role, spec.family, used=False)
                if isinstance(exc, BudgetExceeded) or not isinstance(exc, Exception):
                    raise
                reason = short_error(exc, self.factory.keys.for_provider(spec.provider))
                log.warning("%s: %s failed (%s), trying the next one", self.role, spec.key, reason)
                attempts.append(Attempt(spec.key, "failed", reason, is_transient(exc)))
                continue
            self.run.release_family(self.role, spec.family, used=True)
            try:
                self.run.usage.check()
            except BudgetExceeded as exc:
                exc.usage.append(result.usage)  # the call that went over still counts
                raise
            return result
        raise AllModelsFailed(self.role, attempts)

    def _call(self, spec: ModelSpec, input: Any, attempts: list[Attempt]) -> ChainResult:
        llm = self.factory.settings.llm
        runnable = self._runnable(spec)
        estimate = estimate_tokens(input) + (self.max_tokens or spec.max_tokens)
        retrying = Retrying(
            stop=stop_after_attempt(llm.max_tries),
            wait=_RetryWait(llm.max_retry_wait_s),
            # A very long retry-after (e.g. daily quota gone) moves on instead of waiting.
            retry=retry_if_exception(
                lambda e: is_transient(e) and (retry_after(e) or 0) <= llm.max_retry_wait_s
            ),
            sleep=self.factory.sleep,
            before_sleep=lambda state: log.info(
                "%s: %s attempt %d failed, retrying", self.role, spec.key, state.attempt_number
            ),
            reraise=True,
        )
        value, latency, input_tokens, output_tokens = retrying(
            self._attempt, spec, runnable, input, estimate
        )
        if self.factory.quota is not None:
            self.factory.quota.record(
                spec.provider, spec.model, tokens=input_tokens + output_tokens
            )
        usage = self.run.usage.record(self.role, spec.key, input_tokens, output_tokens, latency)
        return ChainResult(value, spec, usage, list(attempts))

    def _attempt(
        self, spec: ModelSpec, runnable: Invokable, input: Any, estimate: int
    ) -> tuple[Any, float, int, int]:
        limiter = self.factory.limiter
        reservation = limiter.acquire(spec.key, estimate)
        start = self.factory.clock()
        try:
            value = runnable.invoke(input)
        except BaseException:
            limiter.settle(reservation, 0)
            raise
        latency = self.factory.clock() - start
        used = token_usage(value)
        input_tokens, output_tokens = used if used is not None else (estimate_tokens(input), 0)
        limiter.settle(reservation, input_tokens + output_tokens)
        return value, latency, input_tokens, output_tokens


class SchemaInstructions:
    """`json_mode` only asks the provider for *some* JSON object; the schema itself is not
    sent. The prompts do not spell out the schema fields either, so for this method the
    JSON schema is added to the system message here, in the model layer."""

    def __init__(self, inner: Invokable, schema: type[BaseModel]) -> None:
        self.inner = inner
        self.instructions = (
            "Answer with a single JSON object, without Markdown fences or any text around "
            "it, that conforms to this JSON schema:\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
            + "\n\nThe object holds your answer: fill in the values of the fields. Do not "
            "repeat the schema itself or its keys such as `properties`, `type` or `$defs`."
        )

    def invoke(self, input: Any) -> Any:
        return self.inner.invoke(with_instructions(input, self.instructions))


def with_instructions(input: Any, text: str) -> Any:
    """Append `text` to the leading system message, or put a system message in front.
    Some providers accept a single system message only, and only at the start."""
    if isinstance(input, str):
        return [SystemMessage(text), HumanMessage(input)]
    if not isinstance(input, Sequence):
        return input
    messages = list(input)
    if messages and isinstance(messages[0], SystemMessage):
        first = messages[0]
        content = first.content if isinstance(first.content, str) else _text(first)
        messages[0] = SystemMessage(f"{content}\n\n{text}")
        return messages
    return [SystemMessage(text), *messages]


class _RetryWait:
    """Wait what the provider asked for (`retry-after`), else back off exponentially."""

    def __init__(self, max_wait_s: float) -> None:
        self._backoff = wait_exponential(multiplier=1, min=1, max=max_wait_s)

    def __call__(self, state: RetryCallState) -> float:
        exc = state.outcome.exception() if state.outcome is not None else None
        asked = retry_after(exc) if exc is not None else None
        return asked if asked is not None else float(self._backoff(state))
