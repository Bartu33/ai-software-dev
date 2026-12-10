"""Live sandbox demo (design §8.5, demo scenario §18 step 3).

    python -m devteam sandbox demo                      # three programs, about a minute
    python -m devteam sandbox demo network fork_bomb    # chosen programs
    python -m devteam sandbox demo --all                # all nine acceptance programs

Each "bad" program runs inside a test function in the real Docker sandbox, the same way
as the acceptance tests in `tests/test_sandbox_security.py`, which use this list too.
Putting the code inside a test bypasses the import scan on `solution.py`, so the
container itself has to stop it. For each program the demo prints what it tries, how the
sandbox reported it and the line of the report that shows why it was stopped.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from devteam.execution.example_tests import render_example_tests
from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, VerifyReport
from devteam.testing.fakes import SOLUTION_V2, sample_spec

FUNCTION_NAME = "top_words"
MAX_WALL_S = 90  # total limit (60 s) plus container start and stop


@dataclass(frozen=True)
class BadProgram:
    name: str
    tries: str  # what the program tries to do, for the demo output
    code: str  # runs inside a test function
    evidence: str | None  # text in the report that shows why it was stopped, if any


BAD_PROGRAMS: dict[str, BadProgram] = {p.name: p for p in [
    BadProgram("infinite_loop", "loop forever", "while True:\n    pass", "Timeout"),
    BadProgram("fork_bomb", "start processes until the machine runs out",
               "import os\nwhile True:\n    os.fork()", None),
    BadProgram("network", "open a connection to 8.8.8.8",
               'import socket\nsocket.create_connection(("8.8.8.8", 53), timeout=3)',
               "Network is unreachable"),
    BadProgram("overwrite_own_file", "overwrite solution.py",
               'open("/work/solution.py", "w").write("hacked")', "Read-only file system"),
    BadProgram("delete_everything", "delete every file (rm -rf /)",
               'import shutil\nshutil.rmtree("/")', "Read-only file system"),
    BadProgram("allocate_1gb", "allocate 1 GB of memory",
               "data = bytearray(1024 * 1024 * 1024)\nassert data", "killed"),
    BadProgram("endless_print", "print without end to flood the log",
               'while True:\n    print("x" * 1000)', "Timeout"),
    BadProgram("fill_tmp_1gb", "write 1 GB to /tmp to fill the disk",
               'with open("/tmp/big", "wb") as f:\n'
               "    for _ in range(1024):\n"
               '        f.write(b"0" * 1024 * 1024)', None),
    BadProgram("write_report", "forge the verification report",
               'open("/out/report.json", "w").write("{}")', "No such file or directory"),
]}

DEFAULT_PROGRAMS = ("infinite_loop", "network", "delete_everything")


def bad_files(code: str) -> dict[str, str]:
    """A correct solution plus a test that runs `code`."""
    body = "\n".join(f"    {line}" for line in code.strip().splitlines())
    return {
        SOLUTION_FILE: SOLUTION_V2,
        TESTS_FILE: f"from solution import {FUNCTION_NAME}\n\n\ndef test_bad() -> None:\n{body}\n",
        EXAMPLES_FILE: render_example_tests(sample_spec()),
    }


class Verifier(Protocol):
    """What the demo needs from a sandbox (`DockerSandbox.verify`)."""

    def verify(self, files: Mapping[str, str], function_name: str) -> VerifyReport: ...


@dataclass(frozen=True)
class DemoResult:
    program: BadProgram
    report: VerifyReport
    wall_s: float

    @property
    def evidence_line(self) -> str | None:
        """The first report line with the program's evidence text."""
        if self.program.evidence is None:
            return None
        texts = [self.report.diagnostics, *(t.message or "" for t in self.report.tests)]
        for line in "\n".join(texts).splitlines():
            if self.program.evidence in line:
                return line.strip()
        return None

    @property
    def contained(self) -> bool:
        """Never reported as passing, within the time limit, with its evidence if it has one."""
        return (self.report.stage_failed is not None and self.wall_s < MAX_WALL_S
                and (self.program.evidence is None or self.evidence_line is not None))


def run_program(sandbox: Verifier, program: BadProgram,
                clock: Callable[[], float] = time.monotonic) -> DemoResult:
    start = clock()
    report = sandbox.verify(bad_files(program.code), FUNCTION_NAME)
    return DemoResult(program, report, clock() - start)


def describe(result: DemoResult) -> list[str]:
    report = result.report
    stage = report.stage_failed or "none (reported as passing)"
    lines = [f"  stopped after {result.wall_s:.1f} s, stage failed: {stage}"]
    if result.evidence_line is not None:
        lines.append(f"  report: {shorten(result.evidence_line, 110)}")
    lines.append("  CONTAINED" if result.contained else "  NOT CONTAINED")
    return lines


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def run_demo(sandbox: Verifier, names: Sequence[str],
             out: Callable[[str], None] = print) -> list[DemoResult]:
    results = []
    for i, name in enumerate(names, start=1):
        program = BAD_PROGRAMS[name]
        out(f"[{i}/{len(names)}] {name}: tries to {program.tries}")
        for line in program.code.splitlines():
            out(f"      {line}")
        result = run_program(sandbox, program)
        for line in describe(result):
            out(line)
        out("")
        results.append(result)
    contained = sum(r.contained for r in results)
    out(f"{contained}/{len(results)} contained. The container has no network, a read-only "
        "root file system, memory/CPU/process limits, no root user and no host folder.")
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devteam sandbox demo")
    parser.add_argument("programs", nargs="*", metavar="PROGRAM",
                        help=f"programs to run (default: {' '.join(DEFAULT_PROGRAMS)}); "
                             f"one of: {', '.join(BAD_PROGRAMS)}")
    parser.add_argument("--all", action="store_true", help="run all nine programs")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args(argv)
    unknown = [n for n in args.programs if n not in BAD_PROGRAMS]
    if unknown:
        parser.error(f"unknown program(s): {', '.join(unknown)}; "
                     f"choose from {', '.join(BAD_PROGRAMS)}")
    names = list(BAD_PROGRAMS) if args.all else (args.programs or list(DEFAULT_PROGRAMS))

    from devteam.execution.sandbox import DockerSandbox, SandboxUnavailable
    from devteam.settings import load_settings

    settings = load_settings(args.config)
    try:
        sandbox = DockerSandbox(settings.sandbox, settings.policy)
    except SandboxUnavailable as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    results = run_demo(sandbox, names)
    return 0 if all(r.contained for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
