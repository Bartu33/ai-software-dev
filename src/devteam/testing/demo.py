"""Shows the flow in the terminal using fake agents (no LLM or Docker needed).

    python -m devteam.testing.demo
"""

from __future__ import annotations

from devteam.graph import build_graph, initial_state, run_config
from devteam.ports import Deps
from devteam.schemas import EXAMPLES_FILE, TESTS_FILE, CodeArtifact, Dispute, VerifyReport
from devteam.settings import Settings
from devteam.testing.fakes import (
    SOLUTION_V1,
    SOLUTION_V2,
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    make_report,
    sample_spec,
    sample_test_artifact,
)


def _run(title: str, reports: list[VerifyReport], fixes: list[CodeArtifact]) -> None:
    settings = Settings()
    spec = sample_spec()
    deps = Deps(
        ScriptedAnalyst([spec]),
        ScriptedDeveloper(CodeArtifact(code=SOLUTION_V1, notes="first draft"), fixes),
        ScriptedQA(sample_test_artifact(spec)),
        ScriptedSandbox(reports),
        settings,
    )
    graph = build_graph(deps)
    state = initial_state("Write a function that finds the 5 most frequent words in a text",
                          settings=settings, mode="auto")
    out = graph.invoke(state, run_config(state["run_id"], settings))

    print(f"\n=== {title} ===")
    for e in out["events"]:
        print(f"  {e['node']:<20} {e['message']}")
    print(f"  -> status: {out['status']} ({out['outcome_reason']}), attempts: {out['attempt']}")


def main() -> None:
    _run("Passes on the first try", [make_report()], [])
    _run(
        "Passes on the second round",
        [make_report(failing=[(EXAMPLES_FILE, "test_example_3")]), make_report()],
        [CodeArtifact(code=SOLUTION_V2, notes="added ValueError for negative k")],
    )
    dispute = Dispute(test_file=EXAMPLES_FILE, test_name="test_example_1",
                      reason="The example expects reverse order on ties",
                      spec_quote="ties broken alphabetically")
    _run(
        "Dispute on an unapproved example -> contested",
        [make_report(failing=[(EXAMPLES_FILE, "test_example_1")])] * 2,
        [CodeArtifact(code=SOLUTION_V1, notes="code is right, example is wrong",
                      disputes=[dispute])],
    )
    _run(
        "Stagnation: the same code came back",
        [make_report(failing=[(TESTS_FILE, "test_case_1")])] * 2,
        [CodeArtifact(code=SOLUTION_V1, notes="no change")],
    )


if __name__ == "__main__":
    main()
