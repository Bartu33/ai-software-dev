"""Model tournament for one role (design §9.5 items 2-4).

    python -m devteam.bench.tournament --role developer --models deepseek:deepseek-flash \\
        groq:openai/gpt-oss-120b --tasks 001 002 --reps 3

Each candidate model runs every task `--reps` times in the given role. The other two roles
are pinned to one fixed model each (default: the first model with an API key in their
config chain; `--fixed analyst=KEY qa=KEY` to choose). Pinned roles have no fallback: a
model that cannot answer aborts the run. Runs are in benchmark mode: the task's signature
is forced on the Analyst and there is no spec approval (`examples_trusted=False`).

After a run, the final code is scored against the task's hidden tests; in the QA
tournament, QA's final tests are also scored against the mutants (`scoring.py`).

Every finished run is one row of `benchmark/results/tournament.csv`, written at once. A
second call with the same arguments skips the (role, model, task, rep) rows already in
the file, so the tournament can be spread over several days of free quota. A run that ends
with `all_models_failed` because of 429/5xx/timeouts (quota gone, model down) is not
written: the tournament stops there and the same command continues later. When the
candidate itself fails for good in its own role (e.g. 400 "Failed to generate JSON",
length limit, invalid output after the repair), the run is written as `aborted` and scored
like any other run: retrying it until it works would hide the model's failures. A run that
a pinned partner ends (no answer or invalid output) says nothing about the candidate: it
is tried again, and after three such tries the tournament stops. A candidate of the fixed
partner's model family (Developer <-> QA, §9.4) is reported and skipped.
"""

from __future__ import annotations

import argparse
import csv
import logging
import statistics
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

from devteam.bench.scoring import (
    BenchSandbox,
    HiddenResult,
    MutantResult,
    make_bench_sandbox,
    reference_total,
    run_hidden,
    run_mutants,
)
from devteam.bench.tasks import TASKS_DIR, Task, TaskError, load_tasks
from devteam.graph import build_graph, initial_state, run_config
from devteam.llm.factory import PARTNER_ROLE, ModelFactory
from devteam.ports import Deps
from devteam.settings import Role, Settings, load_api_keys, load_settings
from devteam.state import Usage

log = logging.getLogger(__name__)

TournamentRole = Literal["developer", "qa"]
RESULTS_CSV = Path("benchmark/results/tournament.csv")
CSV_FIELDS = [
    "time", "role", "model", "task", "rep", "difficulty", "status", "outcome_reason",
    "fix_rounds", "hidden_passed", "hidden_total", "hidden_rate", "hidden_detail",
    "qa_reference_ok", "mutants_caught", "mutants_total", "mutant_rate", "mutant_detail",
    "tokens", "calls", "duration_s", "models",
]

MakeDeps = Callable[[ModelFactory], Deps]


class StopTournament(RuntimeError):
    """A run could not reach a model; the rest waits for the next call."""


class FixedRoleFailed(RuntimeError):
    """A pinned partner (not the candidate) ended the run; the run says nothing about the
    candidate and is tried again."""


FIXED_ROLE_TRIES = 3  # a fixed role that keeps failing stops the tournament


def fixed_models(
    factory: ModelFactory, role: TournamentRole, given: Mapping[Role, str]
) -> dict[Role, str]:
    """The model every other role is pinned to."""
    fixed: dict[Role, str] = {}
    for other in get_args(Role):
        if other == role:
            continue
        if other in given:
            fixed[other] = given[other]
            continue
        chain = factory.available(other)
        if not chain:
            raise ValueError(f"{other}: no model with an API key to pin")
        fixed[other] = chain[0].key
    return fixed


def family_conflict(
    factory: ModelFactory, role: TournamentRole, candidate: str, fixed: Mapping[Role, str]
) -> str | None:
    partner = PARTNER_ROLE[role]
    mine = factory.spec_for(role, candidate).family
    theirs = factory.spec_for(partner, fixed[partner]).family
    if mine != theirs:
        return None
    return (f"{candidate} is of family {mine!r} like the fixed {partner} {fixed[partner]}; "
            "Developer and QA must not share a family (skipped)")


def done_rows(path: Path) -> set[tuple[str, str, str, int]]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8", newline="") as f:
        return {(r["role"], r["model"], r["task"], int(r["rep"])) for r in csv.DictReader(f)}


def append_row(path: Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)


def models_used(usage: Sequence[Usage]) -> str:
    pairs: list[str] = []
    for u in usage:
        pair = f"{u['node']}={u['model']}"
        if pair not in pairs:
            pairs.append(pair)
    return "; ".join(pairs)


@dataclass
class Report:
    written: int = 0
    already_done: int = 0
    skipped: list[str] = field(default_factory=list)  # family conflicts
    stopped: str | None = None


@dataclass
class Tournament:
    role: TournamentRole
    factory: ModelFactory
    settings: Settings
    tasks: Sequence[Task]
    sandbox: BenchSandbox
    make_deps: MakeDeps
    fixed: Mapping[Role, str]
    csv_path: Path = RESULTS_CSV
    clock: Callable[[], float] = time.monotonic
    on_row: Callable[[dict[str, Any]], None] | None = None
    _totals: dict[str, int] = field(default_factory=dict)

    def run(self, candidates: Sequence[str], reps: int) -> Report:
        report = Report()
        done = done_rows(self.csv_path)
        for model in candidates:
            conflict = family_conflict(self.factory, self.role, model, self.fixed)
            if conflict:
                report.skipped.append(conflict)
                continue
            factory = self.factory.pinned({**self.fixed, self.role: model})
            for task in self.tasks:
                for rep in range(1, reps + 1):
                    if (self.role, model, task.id, rep) in done:
                        report.already_done += 1
                        continue
                    try:
                        row = self.run_with_retries(factory, model, task, rep)
                    except StopTournament as exc:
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

    def run_with_retries(self, factory: ModelFactory, model: str, task: Task,
                         rep: int) -> dict[str, Any]:
        for _ in range(FIXED_ROLE_TRIES - 1):
            try:
                return self.run_one(factory, model, task, rep)
            except FixedRoleFailed as exc:
                log.warning("%s; trying the run again", exc)
        try:
            return self.run_one(factory, model, task, rep)
        except FixedRoleFailed as exc:
            raise StopTournament(f"{exc} ({FIXED_ROLE_TRIES} tries)") from exc

    def run_one(self, factory: ModelFactory, model: str, task: Task, rep: int) -> dict[str, Any]:
        total = self.hidden_total(task)  # also proves the reference passes before spending
        graph = build_graph(self.make_deps(factory))
        state = initial_state(task.meta.request, settings=self.settings, mode="benchmark",
                              forced_signature=task.meta.signature)
        start = self.clock()
        out: dict[str, Any] = dict(graph.invoke(state, run_config(state["run_id"],
                                                                  self.settings)))
        duration = self.clock() - start
        reason = out.get("outcome_reason")
        if reason in ("all_models_failed", "invalid_agent_output"):
            first = out.get("aborts", [{}])[0]
            where = f"{model} on {task.id} rep {rep}: {first.get('message', '')}"
            if not self.own_node(first):
                raise FixedRoleFailed(f"fixed {first.get('node')} failed; {where}")
            if reason == "all_models_failed" and first.get("transient") is not False:
                raise StopTournament(where)

        final = out.get("final") or {}
        hidden = run_hidden(self.sandbox, task, final.get("code", ""), total)
        tests = final.get("tests", "")
        # a QA run that aborted before writing any tests gets no mutant score (counts as 0)
        mutants = run_mutants(self.sandbox, task, tests) if self.role == "qa" and tests else None
        usage: list[Usage] = out.get("usage", [])
        return self._row(model, task, rep, out, hidden, mutants, usage, duration)

    def own_node(self, abort: Mapping[str, Any]) -> bool:
        """The abort came from the candidate's role, not from a pinned partner."""
        return str(abort.get("node", "")).startswith(f"{self.role}_")

    def _row(
        self,
        model: str,
        task: Task,
        rep: int,
        out: Mapping[str, Any],
        hidden: HiddenResult,
        mutants: MutantResult | None,
        usage: Sequence[Usage],
        duration: float,
    ) -> dict[str, Any]:
        rate = mutants.rate if mutants is not None else None
        return {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "role": self.role,
            "model": model,
            "task": task.id,
            "rep": rep,
            "difficulty": task.meta.difficulty,
            "status": out.get("status", ""),
            "outcome_reason": out.get("outcome_reason", ""),
            "fix_rounds": out.get("attempt", 0),
            "hidden_passed": hidden.passed,
            "hidden_total": hidden.total,
            "hidden_rate": f"{hidden.rate:.3f}",
            "hidden_detail": hidden.detail,
            "qa_reference_ok": "" if mutants is None else int(mutants.reference_ok),
            "mutants_caught": "" if mutants is None else len(mutants.caught),
            # scorable mutants only (invalid ones are listed in mutant_detail)
            "mutants_total": "" if mutants is None else (
                mutants.total if mutants.reference_ok else len(task.mutants)),
            "mutant_rate": "" if rate is None else f"{rate:.3f}",
            "mutant_detail": "" if mutants is None else mutants.detail,
            "tokens": sum(u["input_tokens"] + u["output_tokens"] for u in usage),
            "calls": len(usage),
            "duration_s": f"{duration:.1f}",
            "models": models_used(usage),
        }


# --- summary --------------------------------------------------------------------------


def _mean_std(values: Sequence[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    return statistics.fmean(values), statistics.stdev(values) if len(values) > 1 else 0.0


@dataclass(frozen=True)
class ModelSummary:
    model: str
    runs: int
    hidden_pass: tuple[float, float]  # share of tasks passing every hidden test, over reps
    hidden_tests: float  # mean share of hidden tests passed
    fix_rounds: float
    duration_s: float
    tokens: float
    mutants: tuple[float, float] | None = None  # QA: mutant catch rate, over reps
    reference_fails: int = 0  # QA: runs whose tests failed on the reference
    aborted: int = 0  # runs that ended "aborted" (candidate failed, budget)


def summarize(rows: Sequence[Mapping[str, str]], role: str,
              models: Sequence[str] | None = None) -> list[ModelSummary]:
    """Mean ± std over the repetitions (§15.3): per rep, the mean over its tasks.
    A QA run whose tests fail on the reference counts as catching no mutant."""
    rows = [r for r in rows if r["role"] == role and (not models or r["model"] in models)]
    names = list(dict.fromkeys(r["model"] for r in rows))
    out = []
    for name in names:
        mine = [r for r in rows if r["model"] == name]
        reps = sorted({int(r["rep"]) for r in mine})

        def per_rep(value: Callable[[Mapping[str, str]], float], rs: list[int] = reps,
                    m: list[Mapping[str, str]] = mine) -> list[float]:
            return [statistics.fmean(value(r) for r in m if int(r["rep"]) == rep)
                    for rep in rs]

        mutants = None
        if role == "qa":
            mutants = _mean_std(per_rep(lambda r: float(r["mutant_rate"] or 0)))
        out.append(ModelSummary(
            model=name,
            runs=len(mine),
            hidden_pass=_mean_std(per_rep(lambda r: float(float(r["hidden_rate"]) == 1.0))),
            hidden_tests=statistics.fmean(float(r["hidden_rate"]) for r in mine),
            fix_rounds=statistics.fmean(float(r["fix_rounds"]) for r in mine),
            duration_s=statistics.fmean(float(r["duration_s"]) for r in mine),
            tokens=statistics.fmean(float(r["tokens"]) for r in mine),
            mutants=mutants,
            reference_fails=sum(r["qa_reference_ok"] == "0" for r in mine),
            aborted=sum(r.get("status") == "aborted" for r in mine),
        ))
    return out


def format_summary(summaries: Sequence[ModelSummary]) -> str:
    def pct(ms: tuple[float, float]) -> str:
        return f"{ms[0] * 100:.0f}% ± {ms[1] * 100:.0f}"

    header = ["model", "runs", "aborted", "hidden pass", "hidden tests", "fix rounds", "time",
              "tokens"]
    qa = any(s.mutants is not None for s in summaries)
    if qa:
        header += ["mutants caught", "ref fails"]
    rows = []
    for s in summaries:
        row = [s.model, str(s.runs), str(s.aborted), pct(s.hidden_pass),
               f"{s.hidden_tests * 100:.0f}%", f"{s.fix_rounds:.1f}",
               f"{s.duration_s:.0f}s", f"{s.tokens:.0f}"]
        if qa:
            row += [pct(s.mutants or (0.0, 0.0)), str(s.reference_fails)]
        rows.append(row)
    table = [header, ["-" * len(h) for h in header], *rows]
    widths = [max(len(r[i]) for r in table) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip()
                     for r in table)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# --- command line ---------------------------------------------------------------------


def parse_fixed(items: Sequence[str]) -> dict[Role, str]:
    fixed: dict[Role, str] = {}
    for item in items:
        role, sep, key = item.partition("=")
        if not sep or role not in get_args(Role) or not key:
            raise ValueError(f"--fixed expects ROLE=PROVIDER:MODEL, got {item!r}")
        fixed[role] = key  # type: ignore[index]  # checked against Role above
    return fixed


def main(argv: Sequence[str] | None = None) -> int:
    from devteam.agents.wiring import build_deps
    from devteam.execution.sandbox import SandboxUnavailable

    parser = argparse.ArgumentParser(prog="python -m devteam.bench.tournament")
    parser.add_argument("--role", required=True, choices=get_args(TournamentRole))
    parser.add_argument("--models", nargs="+", required=True, metavar="PROVIDER:MODEL")
    parser.add_argument("--tasks", nargs="*", help="task folders or numbers (default: all)")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--fixed", nargs="*", default=[], metavar="ROLE=PROVIDER:MODEL")
    parser.add_argument("--tasks-dir", type=Path, default=TASKS_DIR)
    parser.add_argument("--out", type=Path, default=RESULTS_CSV)
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    settings = load_settings(args.config)
    keys = load_api_keys()
    try:
        tasks = load_tasks(args.tasks_dir, args.tasks)
        factory = ModelFactory.from_settings(settings, keys)
        fixed = fixed_models(factory, args.role, parse_fixed(args.fixed))
        for key in [*fixed.values(), *args.models]:
            factory.spec_for(args.role, key)  # unknown model ids fail before any run
        sandbox = make_bench_sandbox(settings)
    except (TaskError, ValueError, SandboxUnavailable) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    def make_deps(f: ModelFactory) -> Deps:
        return build_deps(settings, keys, factory=f, sandbox=sandbox)

    def progress(row: dict[str, Any]) -> None:
        print(f"{row['model']} {row['task']} rep {row['rep']}: {row['status']}, hidden "
              f"{row['hidden_passed']}/{row['hidden_total']}, {row['tokens']} tokens, "
              f"{row['duration_s']}s", flush=True)

    print(f"role {args.role}; fixed: " + ", ".join(f"{r}={k}" for r, k in fixed.items()))
    tournament = Tournament(args.role, factory, settings, tasks, sandbox, make_deps, fixed,
                            csv_path=args.out, on_row=progress)
    try:
        report = tournament.run(args.models, max(1, args.reps))
    except ValueError as exc:  # a task whose reference fails its own hidden tests
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    for message in report.skipped:
        print(f"skipped: {message}")
    print(f"{report.written} runs written, {report.already_done} already in {args.out}")
    print(f"\n{format_summary(summarize(read_rows(args.out), args.role, args.models))}")
    if report.stopped:
        print(f"\nstopped: {report.stopped}\nrun the same command again to continue")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
