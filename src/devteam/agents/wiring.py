"""Building the real `Deps`: settings -> ModelFactory -> three agents + sandbox."""

from __future__ import annotations

from devteam.agents.analyst import Analyst
from devteam.agents.developer import Developer
from devteam.agents.qa import QA
from devteam.execution.sandbox import make_sandbox
from devteam.llm.calllog import CallLog
from devteam.llm.factory import ModelFactory, preload_providers
from devteam.llm.runs import RunRegistry
from devteam.ports import Deps, Sandbox
from devteam.settings import ApiKeys, Settings


def build_deps(
    settings: Settings,
    keys: ApiKeys,
    *,
    factory: ModelFactory | None = None,
    sandbox: Sandbox | None = None,
) -> Deps:
    """One factory and one run registry shared by the three agents, so the budget and
    the Developer/QA family rule are per run, not per agent."""
    if factory is None:
        factory = ModelFactory.from_settings(settings, keys)
        # Import every provider package with a key now, before the graph runs the
        # Developer and QA in parallel threads (see llm.factory._BUILD_LOCK).
        preload_providers({spec.provider for specs in settings.models.values() for spec in specs
                           if keys.for_provider(spec.provider) is not None})
    runs = RunRegistry(settings)
    calls = CallLog.for_runs(settings.output.runs_dir, keys)  # runs/<run_id>/llm/ (§11)
    return Deps(
        analyst=Analyst(factory, runs, calls),
        developer=Developer(factory, runs, calls),
        qa=QA(factory, runs, calls),
        sandbox=sandbox or make_sandbox(settings),
        settings=settings,
    )
