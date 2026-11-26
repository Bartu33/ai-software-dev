"""Turns the runner's output into a VerifyReport (design §5.2, §8.3)."""

from __future__ import annotations

import json

from pydantic import ValidationError

from devteam.execution.runner import MAX_DIAGNOSTICS, REPORT_PREFIX, truncate
from devteam.schemas import VerifyReport

OOM_EXIT_CODE = 137


def crash_report(output: str, *, timed_out: bool, exit_code: int | None = None) -> VerifyReport:
    """Report for a sandbox run that ended without a usable report line.

    Treated as a "timeout" so the router sends it to the Developer with the
    "infinite loop / inefficient algorithm" hint, which also covers memory blow-ups.
    """
    if timed_out:
        reason = "the sandbox hit its total time limit and was stopped"
    elif exit_code == OOM_EXIT_CODE:
        reason = "the sandbox was killed (exit code 137, most likely out of memory)"
    else:
        reason = f"the sandbox stopped without a report (exit code {exit_code})"
    tail = output[-MAX_DIAGNOSTICS:].strip()
    return VerifyReport(
        stage_failed="timeout",
        diagnostics=truncate(f"{reason}\n{tail}".strip(), MAX_DIAGNOSTICS),
    )


def parse_runner_output(
    output: str, *, timed_out: bool = False, exit_code: int | None = None
) -> VerifyReport:
    """The LAST `@@REPORT@@` line wins; anything else is treated as a crash."""
    if timed_out:
        return crash_report(output, timed_out=True, exit_code=exit_code)
    lines = [ln for ln in output.splitlines() if ln.startswith(REPORT_PREFIX)]
    if not lines:
        return crash_report(output, timed_out=False, exit_code=exit_code)
    try:
        data = json.loads(lines[-1][len(REPORT_PREFIX):])
        return VerifyReport.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        return crash_report(f"invalid report: {exc}\n{output}", timed_out=False,
                            exit_code=exit_code)
