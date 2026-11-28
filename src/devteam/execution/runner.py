"""Verification runner (design §5.2).

Runs inside the sandbox container as PID 1 (and, in the development-only
subprocess backend, as a plain child process). It must only use the standard
library: inside the container only pytest, pytest-timeout, ruff and mypy are
installed, not this project.

Stages, stopping at the first blocking failure:
    1. syntax   - ast.parse on every file
    2. imports  - AST scan of solution.py (early feedback, not a security boundary)
    3. lint     - ruff, real errors only (blocking); broad style rules (report only)
    4. types    - mypy on solution.py
    5. tests    - pytest, results read from JUnit XML

With TESTS_ONLY=1 (benchmark: hidden tests, mutants) stages 3 and 4 are skipped and only
test_solution.py is run, so a score measures behavior, not style or typing.

Every tool runs in a child process whose output goes into a pipe that is read
with a size cap, so an endless `print` can neither fill memory nor the disk.
The result is printed as one line: `@@REPORT@@ {json}`.
"""

from __future__ import annotations

import ast
import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPORT_PREFIX = "@@REPORT@@ "

SOLUTION = "solution.py"
TESTS = "test_solution.py"
EXAMPLES = "test_examples.py"
ALL_FILES = (SOLUTION, TESTS, EXAMPLES)

MAX_OUTPUT = 65_536
MAX_DIAGNOSTICS = 4_000
MAX_MESSAGE = 1_500
MAX_TESTS = 200
MAX_STYLE_WARNINGS = 20

DEFAULT_BANNED = (
    "os", "subprocess", "socket", "shutil", "ctypes", "multiprocessing", "threading",
    "importlib", "pickle", "signal", "pathlib",
)
# Only real errors block: syntax errors, invalid comparisons/statements, undefined names.
LINT_RULES = "E9,F63,F7,F82"
STYLE_RULES = "E,W,F,B,UP,SIM"
TIMEOUT_MARKER = "Timeout ("  # pytest-timeout: "Failed: Timeout (>5.0s) from pytest-timeout."


@dataclass
class Config:
    work_dir: Path
    tmp_dir: Path
    function_name: str
    banned: frozenset[str]
    allowed_extra: frozenset[str]
    per_test_timeout: float
    pytest_timeout: float
    tool_timeout: float
    mypy_strict: bool
    tests_only: bool = False

    @classmethod
    def from_env(cls) -> Config:
        env = os.environ

        def names(key: str, default: tuple[str, ...] = ()) -> frozenset[str]:
            raw = env.get(key)
            items = default if raw is None else tuple(raw.split(","))
            return frozenset(i.strip() for i in items if i.strip())

        return cls(
            work_dir=Path(env.get("WORK_DIR", "/work")),
            tmp_dir=Path(env.get("TMP_DIR", "/tmp")),
            function_name=env.get("FUNCTION_NAME", ""),
            banned=names("BANNED_MODULES", DEFAULT_BANNED),
            allowed_extra=names("ALLOWED_IMPORTS"),
            per_test_timeout=float(env.get("PER_TEST_TIMEOUT", "5")),
            pytest_timeout=float(env.get("PYTEST_TIMEOUT", "40")),
            tool_timeout=float(env.get("TOOL_TIMEOUT", "30")),
            mypy_strict=env.get("MYPY_STRICT", "1") != "0",
            tests_only=env.get("TESTS_ONLY", "0") == "1",
        )


@dataclass
class Report:
    stage_failed: str | None = None
    failing_file: str | None = None
    diagnostics: str = ""
    tests: list[dict[str, Any]] = field(default_factory=list)
    style_warnings: list[str] = field(default_factory=list)

    def to_dict(self, duration_s: float) -> dict[str, Any]:
        failed = sum(t["outcome"] in ("failed", "error") for t in self.tests)
        passed = sum(t["outcome"] == "passed" for t in self.tests)
        return {
            "stage_failed": self.stage_failed,
            "failing_file": self.failing_file,
            "diagnostics": truncate(self.diagnostics, MAX_DIAGNOSTICS),
            "tests": self.tests[:MAX_TESTS],
            "passed": passed,
            "failed": failed,
            "duration_s": round(duration_s, 3),
            "style_warnings": self.style_warnings[:MAX_STYLE_WARNINGS],
        }


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 16] + "\n...[truncated]"


# ------------------------------------------------------------------ child processes


@dataclass
class ToolResult:
    returncode: int | None  # None means the tool timed out and was killed
    output: str


def run_tool(args: list[str], cwd: Path, timeout: float, env: dict[str, str]) -> ToolResult:
    """Run a child process; keep only the first MAX_OUTPUT bytes of its output."""
    proc = subprocess.Popen(
        args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=sys.platform != "win32",  # own process group, killed as a whole
    )
    chunks: list[bytes] = []
    kept = 0

    def reader() -> None:
        nonlocal kept
        assert proc.stdout is not None
        while chunk := proc.stdout.read(8192):
            if kept < MAX_OUTPUT:
                chunks.append(chunk[: MAX_OUTPUT - kept])
                kept += len(chunks[-1])
            # anything beyond the cap is read and dropped

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        returncode: int | None = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        returncode = None
        _kill(proc)
    thread.join(timeout=5)
    return ToolResult(returncode, b"".join(chunks).decode("utf-8", errors="replace"))


def _kill(proc: subprocess.Popen[bytes]) -> None:
    try:
        # A sys.platform check (not os.name) lets mypy skip the POSIX-only branch on Windows.
        if sys.platform == "win32":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)  # the whole group, children included
    except (ProcessLookupError, PermissionError):
        pass
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=5)


def tool_env(cfg: Config) -> dict[str, str]:
    keep = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG")
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update(
        HOME=str(cfg.tmp_dir),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUNBUFFERED="1",
        PYTHONIOENCODING="utf-8",
        MYPY_CACHE_DIR=str(cfg.tmp_dir / "mypy"),
    )
    return env


# --------------------------------------------------------------------------- stages


def check_syntax(cfg: Config, report: Report) -> bool:
    for name in ALL_FILES:
        source = (cfg.work_dir / name).read_text(encoding="utf-8")
        try:
            ast.parse(source, filename=name)
        except SyntaxError as exc:
            line = (exc.text or "").rstrip()
            report.stage_failed, report.failing_file = "syntax", name
            report.diagnostics = f"{name}:{exc.lineno}:{exc.offset}: SyntaxError: {exc.msg}\n{line}"
            return False
    return True


def check_imports(cfg: Config, report: Report) -> bool:
    tree = ast.parse((cfg.work_dir / SOLUTION).read_text(encoding="utf-8"))
    stdlib = set(sys.stdlib_module_names)
    problems: list[str] = []
    for node in ast.walk(tree):
        modules: list[tuple[str, int]] = []
        if isinstance(node, ast.Import):
            modules = [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                problems.append(f"line {node.lineno}: relative imports are not allowed")
                continue
            modules = [(node.module or "", node.lineno)]
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == "__import__"):
            problems.append(f"line {node.lineno}: __import__() is not allowed")
        for module, lineno in modules:
            top = module.split(".")[0]
            if top in cfg.banned:
                problems.append(f"line {lineno}: module '{top}' is not allowed")
            elif top not in stdlib and top not in cfg.allowed_extra:
                problems.append(f"line {lineno}: module '{top}' is not in the standard library "
                                "and not in allowed_imports")
    if problems:
        report.stage_failed, report.failing_file = "imports", SOLUTION
        report.diagnostics = "\n".join(problems)
        return False
    return True


def _file_of(line: str) -> str | None:
    """Which of our files does a `file:line:col: message` line refer to?"""
    head = line.split(":", 1)[0].replace("\\", "/").rsplit("/", 1)[-1]
    return head if head in ALL_FILES else None


def check_lint(cfg: Config, report: Report, env: dict[str, str]) -> bool:
    base = [sys.executable, "-m", "ruff", "check", "--no-cache", "--quiet",
            "--output-format", "concise", "--isolated"]
    result = run_tool([*base, "--select", LINT_RULES, *ALL_FILES], cfg.work_dir,
                      cfg.tool_timeout, env)
    if result.returncode is None:
        report.stage_failed, report.diagnostics = "timeout", "ruff timed out"
        return False
    if result.returncode != 0:
        lines = [ln for ln in result.output.splitlines() if ln.strip()]
        files = {f for ln in lines if (f := _file_of(ln))}
        report.stage_failed = "lint"
        # The Developer's file first: errors there are fixed before anything else.
        report.failing_file = next((f for f in ALL_FILES if f in files), None)
        report.diagnostics = result.output
        return False

    style = run_tool([*base, "--select", STYLE_RULES, SOLUTION], cfg.work_dir,
                     cfg.tool_timeout, env)
    report.style_warnings = [ln for ln in style.output.splitlines()
                             if ln.strip() and _file_of(ln)]
    return True


def check_types(cfg: Config, report: Report, env: dict[str, str]) -> bool:
    mode = ["--strict"] if cfg.mypy_strict else ["--disallow-untyped-defs"]
    args = [sys.executable, "-m", "mypy", *mode, "--cache-dir", str(cfg.tmp_dir / "mypy"),
            "--no-error-summary", "--hide-error-context", "--no-color-output", SOLUTION]
    result = run_tool(args, cfg.work_dir, cfg.tool_timeout, env)
    if result.returncode is None:
        report.stage_failed, report.diagnostics = "timeout", "mypy timed out"
        report.failing_file = SOLUTION
        return False
    if result.returncode != 0:
        report.stage_failed, report.failing_file = "types", SOLUTION
        report.diagnostics = result.output
        return False
    return True


def parse_junit(xml_text: str) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """JUnit XML -> (test results, collection errors as (file, text))."""
    root = ET.fromstring(xml_text)
    tests: list[dict[str, Any]] = []
    collection_errors: list[tuple[str, str]] = []
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        failure = case.find("failure")
        error = case.find("error")
        skipped = case.find("skipped")
        problem = failure if failure is not None else error
        detail = ""
        if problem is not None:
            detail = f"{problem.get('message', '')}\n{problem.text or ''}".strip()

        if not classname:  # pytest reports collection errors this way
            file = name if name.endswith(".py") else f"{name.rsplit('.', 1)[-1]}.py"
            collection_errors.append((file, detail))
            continue

        module, _, cls = classname.partition(".")
        file = f"{module.rsplit('.', 1)[-1]}.py"
        full_name = f"{cls}::{name}" if cls else name
        if failure is not None:
            outcome = "failed"
        elif error is not None:
            outcome = "error"
        elif skipped is not None:
            outcome = "skipped"
        else:
            outcome = "passed"
        tests.append({
            "file": file,
            "name": full_name,
            "outcome": outcome,
            "message": truncate(detail, MAX_MESSAGE) if detail else None,
        })
    return tests, collection_errors


def test_files(cfg: Config) -> tuple[str, ...]:
    return (TESTS,) if cfg.tests_only else (TESTS, EXAMPLES)


def run_tests(cfg: Config, report: Report, env: dict[str, str]) -> None:
    junit = cfg.tmp_dir / "junit.xml"
    junit.unlink(missing_ok=True)
    args = [
        sys.executable, "-m", "pytest", "-q", "--tb=short", "-s",
        "-p", "no:cacheprovider", "--rootdir", str(cfg.work_dir),
        f"--timeout={cfg.per_test_timeout:g}", f"--junitxml={junit}",
        *test_files(cfg),
    ]
    result = run_tool(args, cfg.work_dir, cfg.pytest_timeout, env)

    tail = result.output[-MAX_DIAGNOSTICS:]
    if result.returncode is None:
        report.stage_failed = "timeout"
        report.diagnostics = f"pytest did not finish within {cfg.pytest_timeout:g}s\n{tail}"
        return
    try:
        tests, collection_errors = parse_junit(junit.read_text(encoding="utf-8"))
    except (OSError, ET.ParseError):
        # No usable JUnit file: pytest was killed (e.g. out of memory, too many
        # processes) or could not write its results (e.g. /tmp is full).
        killed = result.returncode < 0 or result.returncode == 137
        # On Windows pytest-timeout ends the whole pytest process on a timeout.
        timed_out = "+ Timeout +" in result.output
        report.stage_failed = "timeout" if killed or timed_out else "collection"
        reason = ("pytest was killed (out of memory or too many processes?)" if killed
                  else "pytest produced no readable test results (is /tmp full?)")
        report.diagnostics = f"{reason} [exit code {result.returncode}]\n{tail}"
        return
    report.tests = tests

    if collection_errors:
        files = [f for f, _ in collection_errors]
        report.stage_failed = "collection"
        report.failing_file = TESTS if TESTS in files else files[0]
        report.diagnostics = "\n\n".join(f"{f}:\n{text}" for f, text in collection_errors)
        return
    collected = {t["file"] for t in tests}
    for test_file in test_files(cfg):
        if test_file not in collected:
            report.stage_failed, report.failing_file = "collection", test_file
            report.diagnostics = f"no tests were collected from {test_file}\n{result.output}"
            return

    failing = [t for t in tests if t["outcome"] in ("failed", "error")]
    if any(TIMEOUT_MARKER in (t["message"] or "") for t in failing):
        report.stage_failed = "timeout"
        report.diagnostics = result.output
    elif failing:
        report.stage_failed = "tests"
        report.diagnostics = result.output
    elif result.returncode != 0:
        report.stage_failed = "collection"
        report.diagnostics = result.output


# ----------------------------------------------------------------------------- main


def run(cfg: Config) -> dict[str, Any]:
    start = time.monotonic()
    report = Report()
    env = tool_env(cfg)
    try:
        missing = [n for n in ALL_FILES if not (cfg.work_dir / n).is_file()]
        if missing:
            report.stage_failed = "collection"
            report.diagnostics = f"missing files: {missing}"
        elif (check_syntax(cfg, report) and check_imports(cfg, report)
              and (cfg.tests_only
                   or (check_lint(cfg, report, env) and check_types(cfg, report, env)))):
            run_tests(cfg, report, env)
    except Exception as exc:  # the runner itself must always produce a report
        report.stage_failed = report.stage_failed or "collection"
        report.diagnostics = f"runner error: {type(exc).__name__}: {exc}"
    return report.to_dict(time.monotonic() - start)


def main() -> None:
    result = run(Config.from_env())
    sys.stdout.write(REPORT_PREFIX + json.dumps(result, ensure_ascii=True) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
