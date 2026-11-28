"""Building the real `Deps`: settings -> ModelFactory -> three agents + sandbox."""

from __future__ import annotations

from devteam.agents.analyst import Analyst
from devteam.agents.developer import Developer
from devteam.agents.qa import QA
from devteam.execution.sandbox import make_sandbox
from devteam.llm.factory import ModelFactory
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
    factory = factory or ModelFactory.from_settings(settings, keys)
    runs = RunRegistry(settings)
    return Deps(
        analyst=Analyst(factory, runs),
        developer=Developer(factory, runs),
        qa=QA(factory, runs),
        sandbox=sandbox or make_sandbox(settings),
        settings=settings,
    )
