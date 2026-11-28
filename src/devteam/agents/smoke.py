"""Developer smoke run: one request end to end with the real agents and sandbox.

    python -m devteam.agents.smoke "a function that returns the n-th Fibonacci number"

Runs like `--yes`: no spec approval, so the example tests are not trusted. Prints the
event stream, then the status, the reason, the number of fix attempts, the models each
role used, the total tokens and the time. A temporary tool until the Phase 4 CLI exists.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Sequence
from typing import Any

from devteam.agents.wiring import build_deps
from devteam.graph import build_graph, initial_state, run_config
from devteam.settings import load_api_keys, load_settings
from devteam.state import Usage


def models_by_role(usage: Sequence[Usage]) -> dict[str, list[str]]:
    roles: dict[str, list[str]] = {}
    for entry in usage:
        models = roles.setdefault(entry["node"], [])
        if entry["model"] not in models:
            models.append(entry["model"])
    return roles


def summary(out: dict[str, Any], duration_s: float | None = None) -> str:
    usage: list[Usage] = out.get("usage", [])
    total = sum(u["input_tokens"] + u["output_tokens"] for u in usage)
    final = out.get("final") or {}
    rows = [
        ("status", str(out.get("status"))),
        ("reason", str(out.get("outcome_reason"))),
        ("result", str(final.get("label", "-"))),
        ("attempts", str(out.get("attempt", 0))),
    ]
    rows += [("aborted", f"{a['node']}: {a['message']}") for a in out.get("aborts", [])]
    rows += [(role, ", ".join(models)) for role, models in models_by_role(usage).items()]
    rows.append(("tokens", f"{total} in {len(usage)} calls"))
    if duration_s is not None:
        rows.append(("time", f"{duration_s:.1f}s"))
    return "\n".join(f"{label + ':':<11}{value}" for label, value in rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devteam.agents.smoke")
    parser.add_argument("request")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--show-code", action="store_true", help="print the final code")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    settings = load_settings(args.config)
    graph = build_graph(build_deps(settings, load_api_keys()))
    state = initial_state(args.request, settings=settings, mode="auto")
    start = time.monotonic()
    out: dict[str, Any] = dict(graph.invoke(state, run_config(state["run_id"], settings)))
    duration = time.monotonic() - start

    for e in out.get("events", []):
        print(f"{e['node']:<20} {e['kind']:<6} {e['message']}")
    final = out.get("final") or {}
    if args.show_code and final.get("code"):
        print(f"\n--- solution.py ---\n{final['code']}")
    print(f"\n{summary(out, duration)}")
    return 0 if out.get("status") == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
