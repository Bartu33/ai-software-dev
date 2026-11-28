"""Probe of the structured output methods (design §9.5 item 1).

    python -m devteam.llm.probe [--models KEY ...] [--schemas spec code tests] [--tries 2]

Every model in `config.yaml` (once, even if several roles list it; models without an API
key are skipped) is built on its own, without the fallback chain, and asked for the three
agent schemas with the agents' real prompts on a fixed small task:

- `Spec` with the Analyst prompt, `CodeArtifact` with the Developer's write prompt and
  `TestArtifact` with the QA write prompt (both from a fixed Fibonacci spec);
- methods in the order `json_schema` -> `function_calling` -> `json_mode`; the first
  method that works ends the search for that schema;
- a method works only if every try (2 by default) has no parsing error and passes the
  Pydantic validation and the agent's own checks (`agents/base.validate_answer`);
- a 429/5xx/timeout that outlasts the retries says nothing about the method: the cell
  stops as UNAVAILABLE instead of moving on, and can be probed again with `--models`.

Rate limits, retries and the daily quota apply as in a run. The result is printed as a
model x schema table and appended to `runs/probe/<date>.csv`, one row per try. The config
is not changed: the working methods are copied into `config.yaml` by hand.
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from devteam.agents.analyst import check_spec
from devteam.agents.base import load_prompt, spec_json, validate_answer
from devteam.agents.developer import check_artifact
from devteam.agents.qa import check_tests
from devteam.llm.factory import AllModelsFailed, ModelChain, ModelFactory, RunContext
from devteam.schemas import CodeArtifact, EdgeCase, Example, Param, Spec, TestArtifact
from devteam.settings import ModelSpec, Role, StructuredMethod, load_api_keys, load_settings

log = logging.getLogger(__name__)

METHODS: tuple[StructuredMethod, ...] = get_args(StructuredMethod)  # probe order
DEFAULT_TRIES = 2
PROBE_REQUEST = "a function that returns the n-th Fibonacci number"
MAX_ERROR = 160
CSV_FIELDS = [
    "time", "model", "schema", "method", "try", "ok", "latency_s",
    "input_tokens", "output_tokens", "unavailable", "error",
]

PROBE_SPEC = Spec(
    title="n-th Fibonacci number",
    summary="Returns the n-th Fibonacci number, with fibonacci(0) == 0.",
    function_name="fibonacci",
    signature="def fibonacci(n: int) -> int",
    docstring="Return the n-th Fibonacci number (F(0) = 0, F(1) = 1).",
    params=[Param(name="n", type="int", description="Index", constraints=">= 0")],
    returns="The n-th Fibonacci number",
    edge_cases=[
        EdgeCase(description="n is 0", expected_behavior="returns 0"),
        EdgeCase(description="n is 1", expected_behavior="returns 1"),
        EdgeCase(description="negative n", expected_behavior="raises ValueError"),
    ],
    examples=[
        Example(call="fibonacci(0)", expected="0"),
        Example(call="fibonacci(1)", expected="1"),
        Example(call="fibonacci(10)", expected="55"),
        Example(call="fibonacci(-1)", raises="ValueError"),
    ],
    assumptions=["n is an int; large n must still be fast (iterative)."],
)


@dataclass(frozen=True)
class SchemaCase:
    name: str
    role: Role  # whose config entry (max_tokens, temperature) is used, if the model has one
    schema: type[BaseModel]
    messages: list[BaseMessage]
    check: Callable[[Any], list[str]]


def schema_cases() -> dict[str, SchemaCase]:
    spec = spec_json(PROBE_SPEC)
    name = PROBE_SPEC.function_name
    return {
        "spec": SchemaCase(
            "Spec", "analyst", Spec,
            load_prompt("analyst").messages(request=PROBE_REQUEST, extra="(none)"),
            lambda s: check_spec(s, None),
        ),
        "code": SchemaCase(
            "CodeArtifact", "developer", CodeArtifact,
            load_prompt("developer_write").messages(spec=spec, function_name=name),
            lambda a: check_artifact(a, PROBE_SPEC, fix_mode=False),
        ),
        "tests": SchemaCase(
            "TestArtifact", "qa", TestArtifact,
            load_prompt("qa_write").messages(spec=spec, function_name=name),
            lambda a: check_tests(a, PROBE_SPEC),
        ),
    }


@dataclass(frozen=True)
class ProbeTry:
    model: str
    schema: str
    method: StructuredMethod
    attempt: int
    ok: bool
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str = ""
    unavailable: bool = False  # 429/5xx/timeout: says nothing about the method


@dataclass
class ProbeCell:
    """One model x schema: the method that worked (None: none did) and every try."""

    model: str
    schema: str
    method: StructuredMethod | None = None
    tries: list[ProbeTry] = field(default_factory=list)
    unavailable: bool = False  # stopped by a transient error: probe this cell again

    @property
    def outcome(self) -> str:
        if self.method is not None:
            return self.method
        return "UNAVAILABLE" if self.unavailable else "NONE"

    @property
    def tokens(self) -> int:
        return sum(t.input_tokens + t.output_tokens for t in self.tries)

    @property
    def latency_s(self) -> float | None:
        ok = [t.latency_s for t in self.tries if t.ok and t.method == self.method]
        return sum(ok) / len(ok) if ok and self.method is not None else None

    def errors(self) -> str:
        failed = {t.method: t.error for t in self.tries if not t.ok}
        return "; ".join(f"{m}: {e}" for m, e in failed.items())


def one_line(text: str, limit: int = MAX_ERROR) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def probe_models(settings_models: dict[Role, list[ModelSpec]]) -> list[str]:
    """Every configured model once, in config order."""
    keys: list[str] = []
    for specs in settings_models.values():
        keys += [s.key for s in specs if s.key not in keys]
    return keys


def spec_for_case(factory: ModelFactory, key: str, case: SchemaCase) -> ModelSpec:
    spec = factory.spec_for(case.role, key)
    role_specs = factory.settings.models.get(case.role, [])
    if spec not in role_specs and role_specs:
        # A model of another role still gets the room this role's answers need.
        spec = spec.model_copy(update={"max_tokens": max(s.max_tokens for s in role_specs)})
    return spec


def probe_cell(
    factory: ModelFactory, key: str, case: SchemaCase, *, tries: int = DEFAULT_TRIES
) -> ProbeCell:
    cell = ProbeCell(key, case.name)
    base = spec_for_case(factory, key, case)
    for method in METHODS:
        spec = base.model_copy(update={"structured_method": method})
        run = RunContext(budget=10**9)  # the probe has no run budget
        chain = ModelChain(factory, case.role, [spec], run, schema=case.schema)
        works = True
        for attempt in range(1, tries + 1):
            result = _try(chain, case, method, attempt)
            cell.tries.append(result)
            if result.unavailable:
                # The provider is overloaded or out of quota; moving on to the next method
                # would blame the method for it. Stop here and report the cell as open.
                cell.unavailable = True
                return cell
            if not result.ok:
                works = False
                break  # one failed try is enough to rule the method out
        if works:
            cell.method = method
            return cell
    return cell


def _try(chain: ModelChain, case: SchemaCase, method: StructuredMethod, attempt: int) -> ProbeTry:
    key = chain.specs[0].key
    try:
        result = chain.invoke(list(case.messages))
    except AllModelsFailed as exc:
        failed = exc.attempts[0] if exc.attempts else None
        reason = failed.reason if failed is not None else str(exc)
        return ProbeTry(key, case.name, method, attempt, False, error=one_line(reason),
                        unavailable=failed is not None and failed.transient)
    u = result.usage
    _, problems = validate_answer(case.schema, result.value, case.check)
    return ProbeTry(
        key, case.name, method, attempt, not problems,
        latency_s=u["latency_s"], input_tokens=u["input_tokens"],
        output_tokens=u["output_tokens"], error=one_line(problems),
    )


def run_probe(
    factory: ModelFactory,
    keys: Sequence[str],
    cases: Sequence[SchemaCase],
    *,
    tries: int = DEFAULT_TRIES,
    on_cell: Callable[[ProbeCell], None] | None = None,
) -> list[ProbeCell]:
    cells = []
    for key in keys:
        for case in cases:
            cell = probe_cell(factory, key, case, tries=tries)
            cells.append(cell)
            if on_cell is not None:
                on_cell(cell)
    return cells


def write_csv(cells: Sequence[ProbeCell], path: Path, *, now: datetime | None = None) -> None:
    """Append one row per try; the header is written when the file is new."""
    stamp = (now or datetime.now(UTC)).isoformat(timespec="seconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if new:
            writer.writeheader()
        for cell in cells:
            for t in cell.tries:
                writer.writerow({
                    "time": stamp, "model": t.model, "schema": t.schema, "method": t.method,
                    "try": t.attempt, "ok": int(t.ok), "latency_s": f"{t.latency_s:.2f}",
                    "input_tokens": t.input_tokens, "output_tokens": t.output_tokens,
                    "unavailable": int(t.unavailable), "error": t.error,
                })


def format_table(cells: Sequence[ProbeCell]) -> str:
    header = ["model", "schema", "method", "latency", "tokens", "failed before / errors"]
    rows = [
        [
            c.model,
            c.schema,
            c.outcome,
            f"{c.latency_s:.1f}s" if c.latency_s is not None else "-",
            str(c.tokens),
            c.errors() or "-",
        ]
        for c in cells
    ]
    table = [header, ["-" * len(h) for h in header], *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header) - 1)]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=False))
        + "  " + row[-1]
        for row in table
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devteam.llm.probe")
    parser.add_argument("--models", nargs="+", metavar="PROVIDER:MODEL",
                        help="only these models (default: every model in config.yaml)")
    parser.add_argument("--schemas", nargs="+", choices=["spec", "code", "tests"],
                        default=["spec", "code", "tests"])
    parser.add_argument("--tries", type=int, default=DEFAULT_TRIES,
                        help="tries per method; all must pass (default: 2)")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--out", help="CSV file (default: runs/probe/<date>.csv)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    settings = load_settings(args.config)
    factory = ModelFactory.from_settings(settings, load_api_keys())
    configured = probe_models(settings.models)
    unknown = [k for k in args.models or [] if k not in configured]
    if unknown:
        print(f"not in config.yaml: {', '.join(unknown)}", file=sys.stderr)
        return 2
    keys = []
    for key in args.models or configured:
        provider = factory.spec_for("analyst", key).provider
        if factory.keys.for_provider(provider) is None:
            print(f"skipping {key}: no API key for {provider}")
        else:
            keys.append(key)

    cases = [schema_cases()[name] for name in args.schemas]

    def progress(cell: ProbeCell) -> None:
        print(f"{cell.model} {cell.schema}: {cell.outcome}", flush=True)

    cells = run_probe(factory, keys, cases, tries=max(1, args.tries), on_cell=progress)
    out = Path(args.out or f"runs/probe/{datetime.now(UTC):%Y-%m-%d}.csv")
    write_csv(cells, out)
    calls = sum(len(c.tries) for c in cells)
    print(f"\n{format_table(cells)}\n")
    print(f"{calls} calls, {sum(c.tokens for c in cells)} tokens; rows appended to {out}")
    return 0 if all(c.method is not None for c in cells) else 1


if __name__ == "__main__":
    sys.exit(main())
