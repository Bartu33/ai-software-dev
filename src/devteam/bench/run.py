"""Benchmark run over the configurations of design §15.2 (Phase 6b).

    python -m devteam.bench.run --configs F --reps 3
    python -m devteam.bench.run --configs F --tasks 001 002 --reps 1

Every (configuration, task, repetition) is one run. A run's final code is scored against
the task's hidden tests in a fresh sandbox container (`scoring.py`), and one row is
written at once to `benchmark/results/bench.csv`. A second call with the same arguments
skips the rows already in the file, so the benchmark can be spread over several days of
free quota (§15.4).

Configurations (§15.2), all implemented:

- `F`: the full system of this design, with every role's fallback chain from
  `config.yaml`, in benchmark mode: the task's signature is forced on the Analyst and
  there is no spec approval (`examples_trusted=False`, §15.1).
- `B0`: one call to the Developer role's chain with only the request and the signature
  (`agents/baseline.py`): no spec, no tests, no fix loop. It never verifies its code, so
  its `own_passed` is empty and it has no self-deception rate.
- `B1`: one agent on the Developer role's chain writes the code AND its tests from the
  request and the signature (`agents/solo.py`); the sandbox verifies them with the same
  stages as F (syntax, lint, `mypy --strict`, pytest) and the same agent fixes either file
  from the full report, for at most `workflow.max_attempts` rounds, stopping early on
  stagnation; the best attempt is kept. No Analyst, no example tests, no disputes.
- `F-noex`: F with `workflow.example_tests` off: the spec still has its examples (the
  Developer and QA see them), but they are not run as test_examples.py; a one-test
  placeholder takes the file's place.
- `F-see`: F with `workflow.qa_sees_code` on: QA writes its tests after the Developer and
  sees the Developer's code (and the current code in every QA fix round), through the
  `qa_write_see` / `qa_fix_see` prompts, which differ from F's only in showing the code.
  Everything else is F. F vs F-see is the experiment behind §2 item 1.

Unlike the model tournament no role is pinned: a configuration is measured the way it is
used. A run that ends with `all_models_failed` because of 429/5xx/timeouts (quota gone, a
provider down) is not written: the benchmark stops there and the same command continues
later. Any other abort (budget, a model's lasting failure, invalid output after the repair)
is the system failing the task, so it is written as `aborted` and scored like any other
run.

Columns besides the hidden score: `own_passed` is 1 when the system itself reported the
run as passed (its own tests and the example tests), 0 when it did not, and empty for a
configuration that does not test its code (B0); a run with `own_passed=1` and a hidden rate
below 1 is self-deception (§15.5).
"""

from __future__ import annotations

import argparse
import csv
import logging
import statistics
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devteam.agents.baseline import NODE as BASELINE_NODE
from devteam.agents.baseline import BaselineDeveloper
from devteam.agents.solo import NODE_FIX as SOLO_FIX
from devteam.agents.solo import NODE_WRITE as SOLO_WRITE
from devteam.agents.solo import SoloArtifact, SoloDeveloper
from devteam.bench.scoring import (
    BenchSandbox,
    HiddenResult,
    make_bench_sandbox,
    reference_total,
    run_hidden,
)
from devteam.bench.tasks import TASKS_DIR, Task, TaskError, load_tasks
from devteam.bench.tournament import models_used
from devteam.execution.example_tests import PLACEHOLDER
from devteam.graph import build_graph, initial_state, run_config
from devteam.llm.runs import run_scope
from devteam.nodes import ABORT_ERRORS, aborted
from devteam.ports import Deps
from devteam.routing import fingerprint
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, VerifyReport
from devteam.settings import Settings, load_api_keys, load_settings
from devteam.state import Usage

log = logging.getLogger(__name__)

RESULTS_CSV = Path("benchmark/results/bench.csv")
CSV_FIELDS = [
    "time", "config", "task", "rep", "difficulty", "category", "status", "outcome_reason",
    "own_passed", "own_label", "fix_rounds", "contested", "hidden_passed", "hidden_total",
    "hidden_rate", "hidden_detail", "abort_node", "abort_message", "tokens", "calls",
    "duration_s", "models", "run_id",
]

# A configuration runs one task once and returns the graph's final state (or a dict with
# the same keys: status, outcome_reason, attempt, final, usage, aborts, run_id).
RunTask = Callable[[Task], Mapping[str, Any]]

CONFIGS: dict[str, str] = {
    "B0": "single LLM call, code only",
    "B1": "single agent: code + tests + fix loop",
    "F": "full system (this design)",
    "F-noex": "full system, example tests off",
    "F-see": "full system, but QA sees the code",
}
PLANNED: dict[str, str] = {}


class StopBench(RuntimeError):
    """A run could not reach a model; the rest waits for the next call."""


def full_system(deps: Deps) -> RunTask:
    """Configuration F: the graph of this design in benchmark mode."""
    settings = deps.settings

    def run(task: Task) -> Mapping[str, Any]:
        graph = build_graph(deps)  # fresh in-memory checkpointer for every run
        state = initial_state(task.meta.request, settings=settings, mode="benchmark",
                              forced_signature=task.meta.signature)
        return dict(graph.invoke(state, run_config(state["run_id"], settings)))

    return run


def without_examples(settings: Settings) -> Settings:
    """Settings of configuration F-noex: F with the example tests off."""
    return settings.model_copy(update={
        "workflow": settings.workflow.model_copy(update={"example_tests": False})})


def qa_sees_code(settings: Settings) -> Settings:
    """Settings of configuration F-see: F, but QA writes its tests after reading the
    Developer's code (and sees the current code in fix rounds)."""
    return settings.model_copy(update={
        "workflow": settings.workflow.model_copy(update={"qa_sees_code": True})})


def single_call(agent: BaselineDeveloper) -> RunTask:
    """Configuration B0: one Developer call, the answer is the final code unverified."""

    def run(task: Task) -> Mapping[str, Any]:
        run_id = uuid.uuid4().hex[:12]
        with run_scope(run_id):
            try:
                result = agent.write(task.meta.request, task.meta.signature)
            except ABORT_ERRORS as exc:
                update = aborted(BASELINE_NODE, exc)  # same abort record as a graph node
                return {**update, "status": "aborted",
                        "outcome_reason": update["aborts"][0]["reason"],
                        "run_id": run_id, "verified": False}
        return {"status": "unverified", "outcome_reason": "single_call", "attempt": 0,
                "final": {"code": result.output.code, "tests": "", "label": "not verified"},
                "usage": result.usage, "aborts": [], "run_id": run_id, "verified": False}

    return run


# B1 has no example tests, but the runner's full mode expects test_examples.py to hold at
# least one test; this placeholder always passes and is left out of every count.
NO_EXAMPLES = PLACEHOLDER


def _own_tests(report: VerifyReport) -> tuple[int, int]:
    """(passed, total) of test_solution.py; (0, 0) when verification stopped earlier."""
    own = [t for t in report.tests if t.file == TESTS_FILE]
    return sum(t.outcome == "passed" for t in own), len(own)


def _solo_passes(report: VerifyReport) -> bool:
    _, total = _own_tests(report)
    return report.stage_failed is None and total > 0 and not report.failing_tests()


def _solo_label(report: VerifyReport) -> str:
    if report.stage_failed not in (None, "tests"):
        return f"verification stopped at the '{report.stage_failed}' stage"
    passed, total = _own_tests(report)
    return f"{passed}/{total} tests passed"


def _solo_score(report: VerifyReport, attempt: int) -> tuple[bool, float, int]:
    """Best-attempt key, like the full system's (§5.3) without the example tests."""
    if report.stage_failed not in (None, "tests"):
        return (False, 0.0, -attempt)
    passed, total = _own_tests(report)
    return (_solo_passes(report), passed / total if total else 0.0, -attempt)


def solo_loop(agent: SoloDeveloper, sandbox: BenchSandbox, settings: Settings) -> RunTask:
    """Configuration B1: one agent writes code and tests, the sandbox verifies them and the
    same agent fixes either file, at most `max_attempts` rounds (stagnation stops early)."""
    max_attempts = settings.workflow.max_attempts

    def run(task: Task) -> Mapping[str, Any]:
        request, signature = task.meta.request, task.meta.signature
        run_id = uuid.uuid4().hex[:12]
        usage: list[Usage] = []
        lines: list[str] = []
        best: tuple[tuple[bool, float, int], SoloArtifact, VerifyReport] | None = None
        last: tuple[str, list[str]] | None = None
        art: SoloArtifact | None = None
        attempt, reason = 0, "max_attempts"

        def final(status: str, why: str, aborts: list[Any]) -> dict[str, Any]:
            if best is not None:
                _, kept, report = best
                result = {"code": kept.code, "tests": kept.tests, "label": _solo_label(report)}
            else:
                result = {"code": art.code if art else "", "tests": art.tests if art else "",
                          "label": "not verified"}
            return {"status": status, "outcome_reason": why, "attempt": attempt,
                    "final": result, "usage": usage, "aborts": aborts, "run_id": run_id}

        try:
            with run_scope(run_id):
                result = agent.write(request, signature)
            usage += result.usage
            art = result.output
            while True:
                report = sandbox.verify({SOLUTION_FILE: art.code, TESTS_FILE: art.tests,
                                         EXAMPLES_FILE: NO_EXAMPLES}, task.function_name)
                score = _solo_score(report, attempt)
                if best is None or score > best[0]:
                    best = (score, art, report)
                failing = sorted(t.name for t in report.failing_tests())
                lines.append(f"- attempt {attempt}: {report.stage_failed or 'all passed'}; "
                             f"failing: {', '.join(failing) or 'none'}")
                if _solo_passes(report):  # a pass always has the best score
                    return final("passed", "all_passed", [])
                current = (fingerprint(art.code, art.tests), failing)
                if current == last:
                    reason = "stagnation"
                    break
                last = current
                if attempt >= max_attempts:
                    break
                attempt += 1
                with run_scope(run_id, usage, attempt):
                    result = agent.fix(request, signature, art, report, "\n".join(lines))
                usage += result.usage
                art = result.output
        except ABORT_ERRORS as exc:
            node = SOLO_FIX if attempt else SOLO_WRITE
            update = aborted(node, exc)
            usage += update["usage"]
            return final("aborted", update["aborts"][0]["reason"], update["aborts"])
        return final("failed", reason, [])

    return run


def done_rows(path: Path) -> set[tuple[str, str, int]]:
    return {(r["config"], r["task"], int(r["rep"])) for r in read_rows(path)}


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def append_row(path: Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)


@dataclass
class Report:
    written: int = 0
    already_done: int = 0
    stopped: str | None = None


@dataclass
class Bench:
    configs: Mapping[str, RunTask]
    tasks: Sequence[Task]
    sandbox: BenchSandbox
    csv_path: Path = RESULTS_CSV
    clock: Callable[[], float] = time.monotonic
    on_row: Callable[[dict[str, Any]], None] | None = None
    _totals: dict[str, int] = field(default_factory=dict)

    def run(self, reps: int) -> Report:
        """Repetition by repetition, so a stop part way leaves whole repetitions behind
        (every configuration has seen the same tasks the same number of times)."""
        report = Report()
        done = done_rows(self.csv_path)
        for rep in range(1, reps + 1):
            for task in self.tasks:
                for name, run_task in self.configs.items():
                    if (name, task.id, rep) in done:
                        report.already_done += 1
                        continue
                    try:
                        row = self.run_one(name, run_task, task, rep)
                    except StopBench as exc:
                        report.stopped = str(exc)
                        return report
                    append_row(self.csv_path, row)
                    report.written += 1
                    if self.on_row is not None:
                        self.on_row(row)
        return report

    def hidden_total(self, task: Task) -> int:
        if task.id not in self._totals:
            self._totals[task.id] = reference_total(self.sandbox, task)
        return self._totals[task.id]

    def run_one(self, name: str, run_task: RunTask, task: Task, rep: int) -> dict[str, Any]:
        total = self.hidden_total(task)  # also proves the reference passes before spending
        start = self.clock()
        out = run_task(task)
        duration = self.clock() - start
        aborts: list[Mapping[str, Any]] = list(out.get("aborts") or [])
        first = aborts[0] if aborts else {}
        if (out.get("outcome_reason") == "all_models_failed"
                and first.get("transient") is not False):
            raise StopBench(f"{name} on {task.id} rep {rep}: {first.get('message', '')}")
        final = out.get("final") or {}
        hidden = run_hidden(self.sandbox, task, final.get("code", ""), total)
        return _row(name, task, rep, out, first, hidden, duration)


def _row(name: str, task: Task, rep: int, out: Mapping[str, Any],
         abort: Mapping[str, Any], hidden: HiddenResult, duration: float) -> dict[str, Any]:
    final = out.get("final") or {}
    usage: list[Usage] = list(out.get("usage") or [])
    status = out.get("status", "")
    return {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": name,
        "task": task.id,
        "rep": rep,
        "difficulty": task.meta.difficulty,
        "category": task.meta.category,
        "status": status,
        "outcome_reason": out.get("outcome_reason", ""),
        # a configuration without its own tests (B0) claims nothing
        "own_passed": int(status == "passed") if out.get("verified", True) else "",
        "own_label": final.get("label", ""),
        "fix_rounds": out.get("attempt", 0),
        "contested": len(out.get("contested_tests") or []),
        "hidden_passed": hidden.passed,
        "hidden_total": hidden.total,
        "hidden_rate": f"{hidden.rate:.3f}",
        "hidden_detail": hidden.detail,
        "abort_node": abort.get("node", ""),
        "abort_message": " ".join(str(abort.get("message", "")).split())[:300],
        "tokens": sum(u["input_tokens"] + u["output_tokens"] for u in usage),
        "calls": len(usage),
        "duration_s": f"{duration:.1f}",
        "models": models_used(usage),
        "run_id": out.get("run_id", ""),
    }


# --- summary --------------------------------------------------------------------------


def _mean_std(values: Sequence[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    return statistics.fmean(values), statistics.stdev(values) if len(values) > 1 else 0.0


@dataclass(frozen=True)
class ConfigSummary:
    config: str
    runs: int
    reps: int
    hidden_pass: tuple[float, float]  # share of tasks passing every hidden test, over reps
    hidden_tests: float  # mean share of hidden tests passed
    own_pass: float | None  # share of runs the system reported as passed (None: no tests)
    self_deception: float | None  # share of reported passes that fail a hidden test
    fix_rounds: float
    duration_s: float
    tokens: float
    aborted: int


def summarize(rows: Sequence[Mapping[str, str]],
              configs: Sequence[str] | None = None) -> list[ConfigSummary]:
    """Mean ± std over the repetitions (§15.3): per rep, the share of its tasks whose
    final code passes every hidden test."""
    rows = [r for r in rows if not configs or r["config"] in configs]
    out = []
    for name in dict.fromkeys(r["config"] for r in rows):
        mine = [r for r in rows if r["config"] == name]
        reps = sorted({int(r["rep"]) for r in mine})
        per_rep = [statistics.fmean(float(float(r["hidden_rate"]) == 1.0)
                                    for r in mine if int(r["rep"]) == rep) for rep in reps]
        judged = [r for r in mine if r["own_passed"] in ("0", "1")]
        claimed = [r for r in judged if r["own_passed"] == "1"]
        out.append(ConfigSummary(
            config=name,
            runs=len(mine),
            reps=len(reps),
            hidden_pass=_mean_std(per_rep),
            hidden_tests=statistics.fmean(float(r["hidden_rate"]) for r in mine),
            own_pass=len(claimed) / len(judged) if judged else None,
            self_deception=(sum(float(r["hidden_rate"]) < 1.0 for r in claimed) / len(claimed)
                            if claimed else (0.0 if judged else None)),
            fix_rounds=statistics.fmean(float(r["fix_rounds"]) for r in mine),
            duration_s=statistics.fmean(float(r["duration_s"]) for r in mine),
            tokens=statistics.fmean(float(r["tokens"]) for r in mine),
            aborted=sum(r["status"] == "aborted" for r in mine),
        ))
    return out


def format_summary(summaries: Sequence[ConfigSummary]) -> str:
    header = ["config", "runs", "reps", "aborted", "hidden pass", "hidden tests", "own pass",
              "self-deception", "fix rounds", "time", "tokens"]
    def pct(value: float | None) -> str:
        return "-" if value is None else f"{value * 100:.0f}%"

    rows = [[s.config, str(s.runs), str(s.reps), str(s.aborted),
             f"{s.hidden_pass[0] * 100:.0f}% ± {s.hidden_pass[1] * 100:.0f}",
             pct(s.hidden_tests), pct(s.own_pass), pct(s.self_deception),
             f"{s.fix_rounds:.1f}",
             f"{s.duration_s:.0f}s", f"{s.tokens:.0f}"] for s in summaries]
    table = [header, ["-" * len(h) for h in header], *rows]
    widths = [max(len(r[i]) for r in table) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip()
                     for r in table)


# --- command line ---------------------------------------------------------------------


def build_configs(names: Sequence[str],
                  builders: Mapping[str, Callable[[], RunTask]]) -> dict[str, RunTask]:
    """The run function of every named configuration, in the order given."""
    unknown = [n for n in names if n not in CONFIGS]
    if unknown:
        planned = [n for n in unknown if n in PLANNED]
        if planned:
            raise ValueError(f"configuration not implemented yet: {', '.join(planned)}")
        raise ValueError(f"unknown configuration: {', '.join(unknown)} "
                         f"(known: {', '.join([*CONFIGS, *PLANNED])})")
    return {n: builders[n]() for n in dict.fromkeys(names)}


def main(argv: Sequence[str] | None = None) -> int:
    from devteam.agents.wiring import build_deps
    from devteam.execution.sandbox import SandboxUnavailable
    from devteam.llm.calllog import CallLog
    from devteam.llm.factory import ModelFactory, preload_providers
    from devteam.llm.runs import RunRegistry

    parser = argparse.ArgumentParser(prog="python -m devteam.bench.run")
    parser.add_argument("--configs", nargs="+", default=list(CONFIGS), metavar="NAME",
                        help=f"configurations to run (implemented: {', '.join(CONFIGS)})")
    parser.add_argument("--tasks", nargs="*", help="task folders or numbers (default: all)")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--tasks-dir", type=Path, default=TASKS_DIR)
    parser.add_argument("--out", type=Path, default=RESULTS_CSV)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--summary", action="store_true",
                        help="only print the summary of the rows already in --out")
    args = parser.parse_args(argv)

    if args.summary:
        print(format_summary(summarize(read_rows(args.out), args.configs)))
        return 0

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    settings: Settings = load_settings(args.config)
    keys = load_api_keys()
    try:
        tasks = load_tasks(args.tasks_dir, args.tasks)
        sandbox = make_bench_sandbox(settings)
        # one factory for every configuration: they share the daily quota and rate limits
        factory = ModelFactory.from_settings(settings, keys)
        preload_providers({spec.provider for specs in settings.models.values()
                           for spec in specs if keys.for_provider(spec.provider) is not None})
        deps = build_deps(settings, keys, factory=factory, sandbox=sandbox)
        calls = CallLog.for_runs(settings.output.runs_dir, keys)
        builders: dict[str, Callable[[], RunTask]] = {
            "B0": lambda: single_call(BaselineDeveloper(factory, RunRegistry(settings), calls)),
            "B1": lambda: solo_loop(SoloDeveloper(factory, RunRegistry(settings), calls),
                                    sandbox, settings),
            "F": lambda: full_system(deps),
            "F-noex": lambda: full_system(build_deps(without_examples(settings), keys,
                                                     factory=factory, sandbox=sandbox)),
            "F-see": lambda: full_system(build_deps(qa_sees_code(settings), keys,
                                                    factory=factory, sandbox=sandbox)),
        }
        configs = build_configs(args.configs, builders)
    except (TaskError, ValueError, SandboxUnavailable) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    def progress(row: dict[str, Any]) -> None:
        print(f"{row['config']} {row['task']} rep {row['rep']}: {row['status']}, hidden "
              f"{row['hidden_passed']}/{row['hidden_total']}, {row['tokens']} tokens, "
              f"{row['duration_s']}s", flush=True)

    reps = max(1, args.reps)
    print(f"configs {', '.join(configs)}; {len(tasks)} tasks x {reps} reps -> {args.out}")
    bench = Bench(configs, tasks, sandbox, csv_path=args.out, on_row=progress)
    try:
        report = bench.run(reps)
    except ValueError as exc:  # a task whose reference fails its own hidden tests
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"{report.written} runs written, {report.already_done} already in {args.out}")
    print(f"\n{format_summary(summarize(read_rows(args.out), list(configs)))}")
    if report.stopped:
        print(f"\nstopped: {report.stopped}\nrun the same command again to continue")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
