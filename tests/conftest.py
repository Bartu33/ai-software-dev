from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from devteam.graph import DevGraph, build_graph, initial_state, run_config
from devteam.ports import Deps
from devteam.schemas import CodeArtifact, Spec, TestArtifact, VerifyReport
from devteam.settings import Settings
from devteam.state import DevState, Mode
from devteam.testing.fakes import (
    SOLUTION_V1,
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    sample_spec,
    sample_test_artifact,
)

# Benchmark task fixtures hold pytest files (hidden_test.py) for the sandbox, not for us.
collect_ignore = ["fixtures"]


@dataclass
class Harness:
    analyst: ScriptedAnalyst
    developer: ScriptedDeveloper
    qa: ScriptedQA
    sandbox: ScriptedSandbox
    settings: Settings
    graph: DevGraph

    def start(self, *, mode: Mode = "auto", request: str = "top 5 words") -> tuple[
        dict[str, Any], dict[str, Any]
    ]:
        state = initial_state(request, settings=self.settings, mode=mode)
        cfg = dict(run_config(state["run_id"], self.settings))
        return self.graph.invoke(state, cfg), cfg  # type: ignore[arg-type]

    def run(self, *, mode: Mode = "auto") -> DevState:
        out, _ = self.start(mode=mode)
        return out  # type: ignore[return-value]


def make_harness(
    *,
    reports: list[VerifyReport],
    dev_fixes: list[CodeArtifact] | None = None,
    qa_fixes: list[TestArtifact] | None = None,
    specs: list[Spec] | None = None,
    settings: Settings | None = None,
) -> Harness:
    settings = settings or Settings()
    spec = sample_spec()
    analyst = ScriptedAnalyst(specs or [spec])
    developer = ScriptedDeveloper(CodeArtifact(code=SOLUTION_V1, notes="v1"), dev_fixes or [])
    qa = ScriptedQA(sample_test_artifact(spec), qa_fixes or [])
    sandbox = ScriptedSandbox(reports)
    graph = build_graph(Deps(analyst, developer, qa, sandbox, settings))
    return Harness(analyst, developer, qa, sandbox, settings, graph)


@pytest.fixture
def spec() -> Spec:
    return sample_spec()
