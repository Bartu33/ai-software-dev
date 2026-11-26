"""Example test generator (§5.1): the generated file must really run under pytest."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from devteam.execution.example_tests import HEADER, render_example_tests
from devteam.execution.test_sources import extract_test_source
from devteam.schemas import Example
from devteam.testing.fakes import SOLUTION_V1, SOLUTION_V2, sample_spec


def _run_pytest(tmp_path: Path, solution: str, tests: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "solution.py").write_text(solution, encoding="utf-8")
    (tmp_path / "test_examples.py").write_text(tests, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_examples.py"],
        cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False,
    )


def test_rendered_file_shape() -> None:
    src = render_example_tests(sample_spec())
    assert src.startswith(HEADER)
    assert "from solution import top_words" in src
    assert "def test_example_1() -> None:" in src
    assert "assert top_words('a b a', 1) == [('a', 2)]" in src
    assert "with pytest.raises(ValueError):" in src
    compile(src, "test_examples.py", "exec")


def test_no_pytest_import_without_raises() -> None:
    examples = [Example(call=f"top_words('a', {i})", expected="[]") for i in range(3)]
    assert "import pytest" not in render_example_tests(sample_spec(examples=examples))


def test_custom_exception_is_imported_from_solution() -> None:
    spec = sample_spec()
    examples = [*spec.examples[:2], Example(call="top_words('x', -1)", raises="BadInput")]
    src = render_example_tests(sample_spec(examples=examples))
    assert "from solution import top_words, BadInput" in src


def test_generated_tests_pass_on_correct_solution(tmp_path: Path) -> None:
    result = _run_pytest(tmp_path, SOLUTION_V2, render_example_tests(sample_spec()))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "3 passed" in result.stdout


def test_generated_tests_catch_buggy_solution(tmp_path: Path) -> None:
    # SOLUTION_V1 does not raise ValueError for negative k, so test_example_3 must fail
    result = _run_pytest(tmp_path, SOLUTION_V1, render_example_tests(sample_spec()))
    assert result.returncode == 1
    assert "test_example_3" in result.stdout
    assert "2 passed" in result.stdout


def test_extract_test_source_handles_params_and_decorators() -> None:
    src = (
        "import pytest\n\n"
        "@pytest.mark.parametrize('k', [1, 2])\n"
        "def test_k(k: int) -> None:\n"
        "    assert k\n\n"
        "class TestGroup:\n"
        "    def test_inner(self) -> None:\n"
        "        assert True\n"
    )
    assert extract_test_source(src, "test_k[1]") == (
        "@pytest.mark.parametrize('k', [1, 2])\ndef test_k(k: int) -> None:\n    assert k"
    )
    inner = extract_test_source(src, "TestGroup::test_inner")
    assert inner is not None and "def test_inner" in inner
    assert extract_test_source(src, "test_missing") is None
    assert extract_test_source("def broken(:", "test_k") is None
