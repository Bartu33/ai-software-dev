"""Shared flow of the LLM agents (design §4, §9.8).

load prompt -> build messages -> role chain (`ModelFactory.structured`) -> validate the
parsed value -> at most ONE repair call per model -> `AgentResult`.

A repair is triggered by a parsing error, a Pydantic validation error, a code field that
does not parse, or an agent-specific check. The repair message carries the problems and
the model's previous answer. If the repaired answer is still invalid, that model is
dropped and the next model of the role's chain starts again from the original messages
(it does not see the rejected answers), again with at most one repair. When no model is
left, `AgentOutputError` is raised and the node aborts the run. There is no repair loop on
one model; the number of models bounds the calls, and the run's token budget still
applies. Every call, the repairs included, is counted in the run's usage.
"""

from __future__ import annotations

import ast
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from string import Template
from typing import Any, ClassVar

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from devteam.llm.calllog import CallInfo, CallKind, CallLog
from devteam.llm.factory import AllModelsFailed, ChainResult, ModelFactory
from devteam.llm.runs import RunRegistry, current_scope
from devteam.llm.usage import BudgetExceeded
from devteam.ports import AgentResult
from devteam.schemas import Spec
from devteam.settings import PolicySettings, Role
from devteam.state import Usage

log = logging.getLogger(__name__)

USER_MARKER = "<!-- user -->"  # splits a prompt file into system and user templates ($name)
MAX_ERROR_CHARS = 3000
MAX_ANSWER_CHARS = 12000


class AgentOutputError(RuntimeError):
    """The agent's answer was still invalid after the repair call (§9.8)."""

    def __init__(self, role: Role, problems: str, usage: list[Usage]) -> None:
        super().__init__(f"{role}: invalid output after one repair call: {problems}")
        self.role = role
        self.problems = problems
        self.usage = usage


# --- prompts --------------------------------------------------------------------------


@dataclass(frozen=True)
class Prompt:
    system: Template
    user: Template

    def messages(self, **values: str) -> list[BaseMessage]:
        return [
            SystemMessage(self.system.substitute(values)),
            HumanMessage(self.user.substitute(values)),
        ]


@cache
def load_prompt(name: str) -> Prompt:
    """`prompts/<name>.md`, read as package data (independent of the working directory)."""
    text = files("devteam").joinpath("prompts", f"{name}.md").read_text(encoding="utf-8")
    system, sep, user = text.partition(USER_MARKER)
    if not sep:
        raise ValueError(f"prompt {name!r} has no {USER_MARKER!r} line")
    return Prompt(Template(system.strip()), Template(user.strip()))


def spec_json(spec: Spec) -> str:
    return json.dumps(spec.model_dump(), ensure_ascii=False, indent=2)


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n... [truncated, {len(text)} chars]"


# --- code checks shared by Developer and QA -------------------------------------------


def parse_code(code: str, field: str = "code") -> tuple[ast.Module | None, list[str]]:
    try:
        return ast.parse(code), []
    except SyntaxError as exc:
        return None, [f"`{field}` is not valid Python: {exc.msg} (line {exc.lineno})"]


# --- the agent ------------------------------------------------------------------------


def answer_text(value: Any) -> str:
    """The model's previous answer as text, for the repair message."""
    if not isinstance(value, dict):
        return str(value)
    parsed = value.get("parsed")
    if isinstance(parsed, BaseModel):
        return parsed.model_dump_json(indent=2)
    if parsed is not None:
        return json.dumps(parsed, ensure_ascii=False, indent=2, default=str)
    raw = value.get("raw")
    tool_calls = getattr(raw, "tool_calls", None)
    if tool_calls:
        return json.dumps(tool_calls[0].get("args"), ensure_ascii=False, indent=2, default=str)
    content = getattr(raw, "content", "")
    return content if isinstance(content, str) else json.dumps(content, default=str)


def repair_message(previous: str, problems: str) -> HumanMessage:
    return HumanMessage(
        "Your previous answer was rejected.\n\n"
        f"Problems:\n{truncate(problems, MAX_ERROR_CHARS)}\n\n"
        f"Your previous answer:\n{truncate(previous, MAX_ANSWER_CHARS)}\n\n"
        "Return the complete corrected answer in the required structure. Fix every "
        "problem listed above and keep everything else that was correct."
    )


class LLMAgent:
    role: ClassVar[Role]

    def __init__(self, factory: ModelFactory, runs: RunRegistry,
                 calls: CallLog | None = None) -> None:
        """`calls` writes every call to `runs/<run_id>/llm/` (none in most tests)."""
        self.factory = factory
        self.runs = runs
        self.calls = calls

    def node_name(self, fix_mode: bool) -> str:
        """The graph node the call belongs to, for the call log."""
        if self.role == "analyst":
            return "analyst"
        return f"{self.role}_{'fix' if fix_mode else 'write'}"

    @property
    def policy(self) -> PolicySettings:
        return self.factory.settings.policy

    def _ask[T: BaseModel](
        self,
        schema: type[T],
        messages: Sequence[BaseMessage],
        check: Callable[[T], list[str]],
        *,
        fix_mode: bool = False,
    ) -> AgentResult[T]:
        run = self.runs.current()
        chain = self.factory.structured(self.role, schema, run, fix_mode=fix_mode)
        usage: list[Usage] = []
        families_before = run.families(self.role)  # kept: earlier calls of the run used them
        dropped: list[str] = []  # models whose answer stayed invalid after their repair

        def call(kind: CallKind, sent: list[BaseMessage]) -> tuple[ChainResult, T | None, str]:
            start = time.monotonic()
            try:
                result = chain.invoke(sent, skip=dropped)
            except Exception as exc:  # no model answered, or the budget ran out
                self._log(kind, sent, schema, fix_mode, time.monotonic() - start, error=exc)
                raise
            usage.append(result.usage)
            output, problems = self._validate(schema, result.value, check)
            self._log(kind, sent, schema, fix_mode, time.monotonic() - start, result=result,
                      problems=problems)
            return result, output, problems

        try:
            while True:
                first, output, problems = call("first", list(messages))
                if output is not None:
                    return AgentResult(output, usage)

                log.info("%s: answer rejected, sending one repair call: %s", self.role, problems)
                repair = [*messages, repair_message(answer_text(first.value), problems)]
                second, output, problems = call("repair", repair)
                if output is not None:
                    return AgentResult(output, usage)

                for spec in (first.spec, second.spec):
                    if spec.key not in dropped:
                        dropped.append(spec.key)
                        if spec.family not in families_before:
                            run.forget_family(self.role, spec.family)
                if not set(chain.keys()) - set(dropped):
                    break
                log.warning("%s: %s still invalid after the repair call, trying the next model",
                            self.role, second.spec.key)
        except (BudgetExceeded, AllModelsFailed) as exc:
            exc.usage[:0] = usage  # keep the calls that succeeded before the failure
            raise
        raise AgentOutputError(self.role, problems, usage)

    def _log(self, kind: CallKind, sent: Sequence[BaseMessage], schema: type[BaseModel],
             fix_mode: bool, duration_s: float, *, result: ChainResult | None = None,
             problems: str = "", error: BaseException | None = None) -> None:
        if self.calls is None:
            return
        scope = current_scope()
        info = CallInfo(run_id=scope.run_id, node=self.node_name(fix_mode), role=self.role,
                        call=kind, attempt=scope.attempt, schema=schema.__name__,
                        messages=sent, duration_s=duration_s)
        self.calls.record(info, result=result, problems=problems, error=error)

    @staticmethod
    def _validate[T: BaseModel](
        schema: type[T], value: Any, check: Callable[[T], list[str]]
    ) -> tuple[T | None, str]:
        return validate_answer(schema, value, check)


def validate_answer[T: BaseModel](
    schema: type[T], value: Any, check: Callable[[T], list[str]]
) -> tuple[T | None, str]:
    """`(output, "")` if the chain's answer is usable, else `(None, problems)`. Also used by
    the probe (`llm/probe.py`), so it measures what the agents accept."""
    if not isinstance(value, dict):
        return None, "the model returned no structured output"
    error = value.get("parsing_error")
    if error is not None:
        return None, f"the answer does not match the schema: {error}"
    parsed = value.get("parsed")
    if parsed is None:
        return None, "the answer contains no structured output"
    try:
        output = parsed if isinstance(parsed, schema) else schema.model_validate(parsed)
    except ValidationError as exc:
        return None, f"the answer does not match the schema: {exc}"
    problems = check(output)
    if problems:
        return None, "\n".join(f"- {p}" for p in problems)
    return output, ""
