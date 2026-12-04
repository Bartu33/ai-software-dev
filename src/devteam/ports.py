"""Interfaces the graph uses to talk to the outside world.

The graph does not know the agents or the sandbox directly; it only knows these
Protocols. Phase 2 plugs in scripted fakes (`devteam.testing.fakes`); Phases 1
and 3 plug in the real sandbox and the LLM agents.

The context classes enforce independent verification **structurally**:
`QAFixContext` has no code field, so the QA agent cannot see the code (§3.2).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from devteam.schemas import CodeArtifact, Dispute, Spec, TestArtifact, VerifyReport
from devteam.settings import Settings
from devteam.state import RoundSummary, Usage


@dataclass(frozen=True)
class AgentResult[T]:
    output: T
    usage: list[Usage] = field(default_factory=list)


@dataclass(frozen=True)
class DeveloperFixContext:
    spec: Spec
    code: str
    report: VerifyReport
    failing_test_sources: dict[str, str]  # result_key -> source code of the test
    history: list[RoundSummary]
    hint: str | None
    examples_trusted: bool


@dataclass(frozen=True)
class QAFixContext:
    spec: Spec
    tests: str
    report: VerifyReport  # only the part about test_solution.py
    disputes: list[Dispute]


class AnalystAgent(Protocol):
    def analyze(
        self,
        request: str,
        *,
        feedback: str | None,
        previous: Spec | None,
        forced_signature: str | None,
    ) -> AgentResult[Spec]: ...


class DeveloperAgent(Protocol):
    def write(self, spec: Spec) -> AgentResult[CodeArtifact]: ...

    def fix(self, ctx: DeveloperFixContext) -> AgentResult[CodeArtifact]: ...


class QAAgent(Protocol):
    """`code` is the Developer's solution. The nodes pass it only when
    `workflow.qa_sees_code` is on (the benchmark's F-see configuration, §15.2); in the
    system it is never passed, and `QAFixContext` has no code field at all."""

    def write(self, spec: Spec, *, code: str | None = None) -> AgentResult[TestArtifact]: ...

    def fix(self, ctx: QAFixContext, *, code: str | None = None) -> AgentResult[TestArtifact]: ...


class Sandbox(Protocol):
    def verify(self, files: Mapping[str, str], function_name: str) -> VerifyReport: ...


@dataclass(frozen=True)
class Deps:
    analyst: AnalystAgent
    developer: DeveloperAgent
    qa: QAAgent
    sandbox: Sandbox
    settings: Settings = field(default_factory=Settings)
