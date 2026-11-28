"""Benchmark task format and loader (design §12, §15.1).

One folder per task, named `NNN_short_name` (three digits, then snake_case):

    benchmark/tasks/001_top_words/
        task.yaml       request, difficulty, category, function_name, signature
        hidden_test.py  hidden pytest tests, `from solution import <function_name>`
        reference.py    a hand-written correct solution
        mutants/*.py    deliberately buggy copies of the reference (QA tournament)

The loader checks the static rules; `check_task` (needs a sandbox) checks the 6a exit
criterion: the reference passes every hidden test and every mutant fails at least one.

    python -m devteam.bench.tasks check [TASK ...] [--tasks-dir benchmark/tasks]
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from devteam.schemas import MODULE_NAME, parse_signature

TASKS_DIR = Path("benchmark/tasks")
TASK_ID = re.compile(r"^\d{3}_[a-z0-9_]+$")
Difficulty = Literal["easy", "medium", "hard"]


class TaskError(ValueError):
    """A task folder breaks the format; the message lists every problem."""


class TaskMeta(BaseModel):
    """`task.yaml`."""

    model_config = ConfigDict(extra="forbid")

    request: str = Field(min_length=1)  # what the system gets, one sentence
    difficulty: Difficulty
    category: str = Field(min_length=1)  # free text, e.g. "strings", "parsing", "graphs"
    function_name: str
    signature: str  # forced on the Analyst in benchmark mode

    @field_validator("signature")
    @classmethod
    def _annotated(cls, value: str) -> str:
        func = parse_signature(value)
        args = [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]
        missing = [a.arg for a in args if a.annotation is None]
        if missing:
            raise ValueError(f"parameters without type annotations: {missing}")
        if func.returns is None:
            raise ValueError("signature has no return type annotation")
        return value


@dataclass(frozen=True)
class Task:
    id: str  # folder name
    path: Path
    meta: TaskMeta
    hidden_test: str
    reference: str
    mutants: dict[str, str] = field(default_factory=dict)  # file name -> code, sorted

    @property
    def function_name(self) -> str:
        return self.meta.function_name


def _defines(code: str, name: str, label: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"{label} is not valid Python: {exc.msg} (line {exc.lineno})"]
    if not any(isinstance(n, ast.FunctionDef) and n.name == name for n in tree.body):
        return [f"{label} must define `def {name}(...)` at top level"]
    return []


def _imports_function(code: str, name: str) -> bool:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    return any(
        isinstance(n, ast.ImportFrom) and n.module == MODULE_NAME
        and any(a.name == name for a in n.names)
        for n in ast.walk(tree)
    )


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_task(path: Path) -> Task:
    """Load and statically check one task folder; raises `TaskError`."""
    problems: list[str] = []
    if not TASK_ID.match(path.name):
        problems.append(f"folder name must look like 001_short_name, got {path.name!r}")
    files = {name: path / name for name in ("task.yaml", "hidden_test.py", "reference.py")}
    missing = [name for name, p in files.items() if not p.is_file()]
    if missing:
        raise TaskError(f"{path.name}: missing {', '.join(missing)}")
    try:
        meta = TaskMeta.model_validate(yaml.safe_load(_read(files["task.yaml"])) or {})
    except (ValidationError, ValueError, yaml.YAMLError) as exc:
        raise TaskError(f"{path.name}: task.yaml: {exc}") from exc
    if parse_signature(meta.signature).name != meta.function_name:
        problems.append("the name in `signature` must be `function_name`")

    hidden, reference = _read(files["hidden_test.py"]), _read(files["reference.py"])
    if not _imports_function(hidden, meta.function_name):
        problems.append(f"hidden_test.py must contain `from solution import "
                        f"{meta.function_name}`")
    problems += _defines(reference, meta.function_name, "reference.py")
    mutants = {p.name: _read(p) for p in sorted((path / "mutants").glob("*.py"))}
    for name, code in mutants.items():
        problems += _defines(code, meta.function_name, f"mutants/{name}")
        if code.strip() == reference.strip():
            problems.append(f"mutants/{name} is identical to reference.py")
    if problems:
        raise TaskError(f"{path.name}: " + "; ".join(problems))
    return Task(path.name, path, meta, hidden, reference, mutants)


def load_tasks(root: Path = TASKS_DIR, ids: Sequence[str] | None = None) -> list[Task]:
    """Every task under `root` (sorted), or the ones named in `ids` (folder name or its
    three-digit number). Raises `TaskError` for a broken task or an unknown id."""
    if not root.is_dir():
        raise TaskError(f"no task folder {root} (benchmark tasks are written in Phase 6a)")
    folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    if ids:
        wanted: list[Path] = []
        for task_id in ids:
            match = [p for p in folders if p.name == task_id or p.name[:3] == task_id]
            if not match:
                raise TaskError(f"unknown task {task_id!r} in {root}")
            wanted += [p for p in match if p not in wanted]
        folders = wanted
    errors, tasks = [], []
    for folder in folders:
        try:
            tasks.append(load_task(folder))
        except TaskError as exc:
            errors.append(str(exc))
    if errors:
        raise TaskError("\n".join(errors))
    if not tasks:
        raise TaskError(f"no tasks in {root}")
    return tasks


def main(argv: Sequence[str] | None = None) -> int:
    from devteam.bench.scoring import check_task, make_bench_sandbox
    from devteam.execution.sandbox import SandboxUnavailable
    from devteam.settings import load_settings

    parser = argparse.ArgumentParser(prog="python -m devteam.bench.tasks")
    parser.add_argument("command", choices=["check"])
    parser.add_argument("tasks", nargs="*", help="task folders or numbers (default: all)")
    parser.add_argument("--tasks-dir", type=Path, default=TASKS_DIR)
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args(argv)
    try:
        tasks = load_tasks(args.tasks_dir, args.tasks)
        sandbox = make_bench_sandbox(load_settings(args.config))
    except (TaskError, SandboxUnavailable) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    failed = 0
    for task in tasks:
        problems = check_task(sandbox, task)
        failed += bool(problems)
        print(f"{task.id}: " + ("OK" if not problems else "; ".join(problems)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
