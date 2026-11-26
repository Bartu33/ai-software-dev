"""JUnit XML parsing in the runner and runner-output parsing on the host (§5.2, §8.3)."""

from __future__ import annotations

import json

from devteam.execution.report import parse_runner_output
from devteam.execution.runner import REPORT_PREFIX, parse_junit, truncate

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" errors="1" failures="1" skipped="1" tests="5">
  <testcase classname="test_solution" name="test_ok" time="0.001"/>
  <testcase classname="test_solution" name="test_bad[2]" time="0.001">
    <failure message="assert 1 == 2">def test_bad(x):\n&gt;   assert 1 == 2</failure>
  </testcase>
  <testcase classname="test_solution.TestGroup" name="test_inner" time="0.001">
    <error message="fixture 'db' not found">E   fixture 'db' not found</error>
  </testcase>
  <testcase classname="test_examples" name="test_example_1" time="0.001">
    <skipped message="skip">skipped</skipped>
  </testcase>
  <testcase classname="test_examples" name="test_example_2" time="5.0">
    <failure message="Failed: Timeout (&gt;5.0s) from pytest-timeout.">+++ Timeout +++</failure>
  </testcase>
</testsuite></testsuites>
"""

COLLECTION_ERROR = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" errors="1" tests="1">
  <testcase classname="" name="test_solution" time="0.000">
    <error message="collection failure">ImportError: cannot import name 'top_words'</error>
  </testcase>
</testsuite></testsuites>
"""


def test_parse_junit_outcomes_and_names() -> None:
    tests, collection = parse_junit(JUNIT)
    assert collection == []
    by_name = {(t["file"], t["name"]): t for t in tests}
    assert by_name[("test_solution.py", "test_ok")]["outcome"] == "passed"
    assert by_name[("test_solution.py", "test_ok")]["message"] is None
    bad = by_name[("test_solution.py", "test_bad[2]")]
    assert bad["outcome"] == "failed" and "assert 1 == 2" in bad["message"]
    assert by_name[("test_solution.py", "TestGroup::test_inner")]["outcome"] == "error"
    assert by_name[("test_examples.py", "test_example_1")]["outcome"] == "skipped"
    assert "Timeout (" in by_name[("test_examples.py", "test_example_2")]["message"]


def test_parse_junit_collection_error() -> None:
    tests, collection = parse_junit(COLLECTION_ERROR)
    assert tests == []
    assert collection == [("test_solution.py",
                           "collection failure\nImportError: cannot import name 'top_words'")]


def test_truncate() -> None:
    assert truncate("short", 10) == "short"
    long = truncate("x" * 100, 40)
    assert len(long) <= 40 and long.endswith("[truncated]")


def _line(**report: object) -> str:
    data = {"stage_failed": None, "failing_file": None, "diagnostics": "", "tests": [],
            "passed": 0, "failed": 0, "duration_s": 0.1, "style_warnings": [], **report}
    return REPORT_PREFIX + json.dumps(data)


def test_last_report_line_wins() -> None:
    # Code under test cannot spoof the result by printing an earlier report line.
    output = "\n".join(["noise", _line(stage_failed="tests", failed=1), _line(passed=3)])
    report = parse_runner_output(output)
    assert report.stage_failed is None and report.passed == 3


def test_missing_report_is_a_crash() -> None:
    report = parse_runner_output("Traceback ...\nboom", exit_code=1)
    assert report.stage_failed == "timeout"
    assert "without a report (exit code 1)" in report.diagnostics
    assert "boom" in report.diagnostics


def test_timeout_and_oom_messages() -> None:
    assert "total time limit" in parse_runner_output(_line(), timed_out=True).diagnostics
    oom = parse_runner_output("", exit_code=137)
    assert oom.stage_failed == "timeout" and "out of memory" in oom.diagnostics


def test_invalid_report_is_a_crash() -> None:
    report = parse_runner_output(REPORT_PREFIX + '{"stage_failed": "nope"}', exit_code=0)
    assert report.stage_failed == "timeout"
    assert "invalid report" in report.diagnostics
