"""Diff tab (design §10.2, §18): what changed in the code and the tests in every round.

The state keeps only the latest code and tests, so the rounds are read from the
checkpoint history (`Session.snapshots`: the state after every step, oldest first). Round
0 is the first draft; round N is fix round N (`state["attempt"]`). Developer and QA edit
different files, so a changed `solution.py` is a Developer fix and a changed
`test_solution.py` a QA fix, also in a dispute round where both act.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE

# state field -> file, in the order the tab shows them
FILES: Final = ((SOLUTION_FILE, "code"), (TESTS_FILE, "tests"), (EXAMPLES_FILE, "example_tests"))
AUTHORS: Final = {SOLUTION_FILE: "Developer", TESTS_FILE: "QA", EXAMPLES_FILE: "Example tests"}
NO_ROUNDS: Final = "No code or tests written yet."


@dataclass(frozen=True)
class FileDiff:
    file: str
    author: str  # "Developer fix", "QA fix"; "Developer", "QA" in the first draft
    diff: str  # unified diff against the file's previous version
    added: int
    removed: int

    @property
    def header(self) -> str:
        return f"{self.file} · {self.author} · +{self.added} -{self.removed}"


@dataclass
class DiffRound:
    number: int  # 0 = first draft
    trigger: str | None  # the verification result that started this fix round
    changes: list[FileDiff] = field(default_factory=list)

    @property
    def title(self) -> str:
        if self.number == 0:
            name = "Round 0 · first draft"
        else:
            who = list(dict.fromkeys(c.author for c in self.changes)) or ["no file changed"]
            name = f"Round {self.number} · {' + '.join(who)}"
        return f"{name} (after: {self.trigger})" if self.trigger else name


def unified(before: str, after: str, file: str) -> tuple[str, int, int]:
    """Unified diff text and the number of added and removed lines."""
    lines = list(difflib.unified_diff(
        before.splitlines(), after.splitlines(),
        fromfile=f"a/{file}" if before else "/dev/null", tofile=f"b/{file}", lineterm=""))
    added = sum(1 for line in lines if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in lines if line.startswith("-") and not line.startswith("---"))
    return "\n".join(lines), added, removed


def trigger(report: Mapping[str, Any] | None) -> str | None:
    """Short text of the verification round a fix answers: "lint failed", "2 tests failed"."""
    if not report:
        return None
    stage = report.get("stage_failed")
    if stage and stage != "tests":
        return f"{stage} failed"
    failed = sum(1 for t in report.get("tests") or [] if t.get("outcome") != "passed")
    if failed:
        return f"{failed} test{'s' if failed != 1 else ''} failed"
    return f"{stage} failed" if stage else None


def rounds(snapshots: Sequence[Mapping[str, Any]]) -> list[DiffRound]:
    """One entry per round, in order; a fix round that changed nothing is kept, empty."""
    result: list[DiffRound] = []
    seen = {file: "" for file, _ in FILES}
    by_number: dict[int, DiffRound] = {}
    for values in snapshots:
        number = int(values.get("attempt") or 0)
        current = by_number.get(number)
        changed = [(file, str(values.get(key) or "")) for file, key in FILES
                   if str(values.get(key) or "") != seen[file]]
        changed = [(file, text) for file, text in changed if text]  # a reset is no edit
        if current is None and (number > 0 or changed):
            # the report in this snapshot is the round the fix answers
            current = DiffRound(number, trigger(values.get("report")) if number else None)
            by_number[number] = current
            result.append(current)
        for file, text in changed:
            assert current is not None
            diff, added, removed = unified(seen[file], text, file)
            author = AUTHORS[file] + (" fix" if number and file != EXAMPLES_FILE else "")
            current.changes.append(FileDiff(file, author, diff, added, removed))
            seen[file] = text
    return result
