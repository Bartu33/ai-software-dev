"""Live check of the role chains in `config.yaml` (Phase 3a).

    python -m devteam.llm.check

For every role, sends one short request through its fallback chain (the same path the
agents use: keys, daily quota order, family rule, rate limits, retries) and prints the
model that answered with the real token usage. All roles share one run context, so the
Developer/QA family rule applies. The exit code is 1 if a role has no working model.
Usage is counted in the daily quota (`runs/quota.sqlite`).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import get_args

from devteam.llm.factory import AllModelsFailed, ChainResult, ModelFactory, RunContext
from devteam.settings import Role, Settings, load_api_keys, load_settings

PROMPT = "Reply with the single word OK"
MAX_TOKENS = 256  # reasoning models need some room before they answer at all


@dataclass(frozen=True)
class RoleCheck:
    role: Role
    result: ChainResult | None = None
    error: str = ""


def check_roles(factory: ModelFactory, settings: Settings) -> list[RoleCheck]:
    run = RunContext(settings.workflow.token_budget_per_run)
    checks = []
    for role in get_args(Role):
        try:
            result = factory.chat(role, run, max_tokens=MAX_TOKENS).invoke(PROMPT)
        except (AllModelsFailed, ValueError) as exc:
            checks.append(RoleCheck(role, error=str(exc)))
        else:
            checks.append(RoleCheck(role, result))
    return checks


def format_table(checks: Sequence[RoleCheck]) -> str:
    header = ["role", "model", "status", "in", "out", "time", "before it"]
    rows = []
    for c in checks:
        if c.result is None:
            rows.append([c.role, "-", "FAIL", "-", "-", "-", c.error])
            continue
        u = c.result.usage
        before = "; ".join(f"{a.model} {a.outcome}: {a.reason}" for a in c.result.attempts)
        rows.append(
            [
                c.role,
                c.result.spec.key,
                "OK",
                str(u["input_tokens"]),
                str(u["output_tokens"]),
                f"{u['latency_s']:.2f}s",
                before or "-",
            ]
        )
    table = [header, ["-" * len(h) for h in header], *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in table
    )


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    settings = load_settings()
    factory = ModelFactory.from_settings(settings, load_api_keys())
    checks = check_roles(factory, settings)
    print(format_table(checks))
    total = sum(
        c.result.usage["input_tokens"] + c.result.usage["output_tokens"]
        for c in checks
        if c.result is not None
    )
    print(f"\ntotal tokens: {total}")
    return 1 if any(c.result is None for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
