"""The "Download report" Markdown file: every section from stored data, no model call."""

from __future__ import annotations

import re
from typing import Any

from streamlit.testing.v1 import AppTest

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE
from devteam.testing.fakes import SOLUTION_V2, make_report, sample_spec, sample_tests
from devteam.ui import diffs, report
from tests.test_streamlit_app import app, click, start  # noqa: F401 - the fixture

USAGE = [
    {"node": "analyst", "model": "groq:openai/gpt-oss-120b", "input_tokens": 900,
     "output_tokens": 700, "latency_s": 2.0},
    {"node": "developer", "model": "groq:openai/gpt-oss-120b", "input_tokens": 1100,
     "output_tokens": 400, "latency_s": 3.0},
    {"node": "developer", "model": "groq:openai/gpt-oss-120b", "input_tokens": 1500,
     "output_tokens": 450, "latency_s": 2.5},
    {"node": "qa", "model": "google_genai:gemini-3.5-flash-lite", "input_tokens": 1000,
     "output_tokens": 600, "latency_s": 4.0},
]


def passed_run() -> dict[str, Any]:
    return {
        "run_id": "abc123", "request": "top  words\nof a text", "mode": "interactive",
        "status": "passed", "outcome_reason": "all checks passed", "attempt": 1,
        "max_attempts": 3, "spec": sample_spec().model_dump(), "usage": USAGE,
        "final": {"code": SOLUTION_V2, "tests": sample_tests(),
                  "example_tests": "def test_example_1() -> None:\n    assert True\n",
                  "report": make_report().model_dump(), "label": "examples ✓, 5/5 tests passed"},
    }


def sections(text: str) -> list[str]:
    return re.findall(r"^## (.+)$", text, flags=re.M)


def test_passed_run_has_every_section() -> None:
    rounds = [diffs.DiffRound(0, None, [diffs.FileDiff(SOLUTION_FILE, "Developer", "", 10, 0)]),
              diffs.DiffRound(1, "1 test failed",
                              [diffs.FileDiff(SOLUTION_FILE, "Developer fix", "", 3, 1)])]
    text = report.run_report_md(passed_run(), rounds, created="2026-12-08 10:00",
                                duration_s=14.2)
    assert sections(text) == ["Request", "Result", "Spec", "Files", "Verification",
                              "Process: fix rounds", "Cost"]
    assert text.startswith("# Run report · abc123\n")
    assert "> top words of a text" in text  # one line
    assert "- **Status:** passed" in text and "- **Fix rounds:** 1" in text
    assert "### Most frequent words" in text and "#### Signature" in text  # nested
    assert "def top_words(text: str, k: int = 5)" in text
    for name in (SOLUTION_FILE, TESTS_FILE, EXAMPLES_FILE):
        assert f"`{name}`" in text
    assert "✓ syntax → ✓ imports" in text and "| test_solution.py | test_case_1 |" in text
    assert "Round 1 · Developer fix (after: 1 test failed)" in text
    assert "| Developer | groq:openai/gpt-oss-120b | 2 | 3,450 |" in text
    assert "| **Total** | | **4** | **6,650** |" in text
    assert "no model was called" in text


def test_aborted_run_says_why_and_what_next() -> None:
    values = {"run_id": "x1", "request": "r", "status": "aborted", "outcome_reason": "aborted",
              "attempt": 0, "final": {"code": "", "tests": "", "example_tests": "",
                                      "report": {}, "label": "aborted before verification"},
              "aborts": [{"node": "qa_write", "reason": "all_models_failed",
                          "message": "no model answered", "transient": False}],
              "usage": []}
    text = report.run_report_md(values)
    assert "- **Status:** aborted" in text
    assert "qa_write: no model answered" in text and "models ping" in text
    assert text.count(report.NOT_REACHED) >= 5  # spec, 3 files, verification, rounds
    assert "_No model call recorded._" in text


def test_old_or_partial_data_does_not_break() -> None:
    assert "# Run report · ?" in report.run_report_md({})
    text = report.run_report_md({"run_id": "y", "spec": {"title": "old schema"}})
    assert "old schema" in text  # shown as stored instead of failing


def test_code_with_fences_and_pipes_keeps_the_markdown_intact() -> None:
    values = passed_run()
    values["final"]["code"] = 'DOC = """```python\nx | y\n```"""\n'
    text = report.run_report_md(values)
    assert "````python\nDOC" in text  # a longer fence around the inner one
    assert report._cell("a | b\nc") == "a \\| b c"


def test_filename() -> None:
    assert report.report_filename("abc123") == "report-abc123.md"


def test_result_tab_offers_the_report(app: AppTest) -> None:  # noqa: F811
    start(app, approval=False)
    labels = [str(b.proto.label) for b in app.get("download_button")]
    assert "Download report" in labels and "Download zip" in labels
    click(app, "New run")  # the page still works after drawing the report
