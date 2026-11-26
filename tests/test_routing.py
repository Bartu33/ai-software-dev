"""Unit tests for every row of the routing table (§5.3) and for dispute arbitration."""

from __future__ import annotations

from typing import Any

import pytest

from devteam.routing import (
    apply_resolutions,
    evaluate,
    filter_report_for_qa,
    is_passing,
    is_stagnant,
    route_failure,
    score_report,
    spec_contains,
    triage_disputes,
)
from devteam.schemas import (
    EXAMPLES_FILE,
    SOLUTION_FILE,
    TESTS_FILE,
    Dispute,
    DisputeResolution,
    Spec,
    VerifyReport,
)
from devteam.state import RoundSummary
from devteam.testing.fakes import make_report

FN = "top_words"


def _state(report: VerifyReport, spec: Spec, **extra: Any) -> dict[str, Any]:
    return {"report": report.model_dump(), "spec": spec.model_dump(), "attempt": 0,
            "max_attempts": 3, "history": [], "contested_tests": [], **extra}


def _round(fp: str = "a", failing: list[str] | None = None, disputed: bool = False) -> RoundSummary:
    return RoundSummary(attempt=0, stage_failed="tests", failing=failing or ["x"],
                        fingerprint=fp, disputed=disputed, passed=1, failed=1)


# ------------------------------------------------------------ route_failure


@pytest.mark.parametrize(
    ("stage", "file", "expected"),
    [
        ("syntax", SOLUTION_FILE, "developer_fix"),
        ("imports", SOLUTION_FILE, "developer_fix"),
        ("lint", SOLUTION_FILE, "developer_fix"),
        ("types", SOLUTION_FILE, "developer_fix"),
        ("syntax", TESTS_FILE, "qa_fix"),
        ("lint", TESTS_FILE, "qa_fix"),
        ("syntax", EXAMPLES_FILE, "finalize"),
        ("timeout", None, "developer_fix"),
    ],
)
def test_static_and_timeout_routing(stage: Any, file: str | None, expected: str) -> None:
    report = make_report(stage=stage, failing_file=file)
    assert route_failure(report, FN) == expected


def test_collection_contract_violation_goes_to_developer() -> None:
    report = make_report(stage="collection", failing_file=TESTS_FILE,
                         diagnostics="ImportError: cannot import name 'top_words' from 'solution'")
    assert route_failure(report, FN) == "developer_fix"


def test_collection_error_raised_inside_solution_goes_to_developer() -> None:
    report = make_report(stage="collection", failing_file=TESTS_FILE,
                         diagnostics='File "/work/solution.py", line 3\nNameError: x')
    assert route_failure(report, FN) == "developer_fix"


def test_other_collection_error_in_tests_goes_to_qa() -> None:
    # "test_solution.py" in the trace must not count as a "solution.py" match
    report = make_report(stage="collection", failing_file=TESTS_FILE,
                         diagnostics='File "/work/test_solution.py", line 9\nNameError: helper')
    assert route_failure(report, FN) == "qa_fix"


def test_failing_tests_go_to_developer() -> None:
    assert route_failure(make_report(failing=[(EXAMPLES_FILE, "test_example_1")]), FN) == \
        "developer_fix"
    assert route_failure(make_report(failing=[(TESTS_FILE, "test_case_1")]), FN) == \
        "developer_fix"


# --------------------------------------------------------------- evaluate


def test_all_passed(spec: Spec) -> None:
    d = evaluate(_state(make_report(), spec))
    assert (d.route, d.status, d.reason) == ("finalize", "passed", "all_passed")


def test_only_contested_failures_count_as_passed(spec: Spec) -> None:
    report = make_report(failing=[(TESTS_FILE, "test_case_2")])
    d = evaluate(_state(report, spec, contested_tests=[f"{TESTS_FILE}::test_case_2"]))
    assert (d.status, d.reason) == ("passed", "passed_with_contested")


def test_inconsistent_tests_stage_is_not_passing() -> None:
    assert not is_passing(VerifyReport(stage_failed="tests", tests=[]), [])


def test_max_attempts(spec: Spec) -> None:
    d = evaluate(_state(make_report(failing=[(TESTS_FILE, "test_case_1")]), spec, attempt=3))
    assert (d.route, d.status, d.reason) == ("finalize", "failed", "max_attempts")


def test_passing_wins_over_max_attempts(spec: Spec) -> None:
    assert evaluate(_state(make_report(), spec, attempt=3)).status == "passed"


def test_stagnation(spec: Spec) -> None:
    report = make_report(failing=[(TESTS_FILE, "test_case_1")])
    d = evaluate(_state(report, spec, history=[_round(), _round()]))
    assert (d.route, d.reason) == ("finalize", "stagnation")
    assert evaluate(_state(report, spec, history=[_round(), _round()]),
                    stagnation_detection=False).route == "developer_fix"


def test_example_generator_bug_aborts(spec: Spec) -> None:
    d = evaluate(_state(make_report(stage="syntax", failing_file=EXAMPLES_FILE), spec))
    assert (d.status, d.reason) == ("aborted", "example_tests_invalid")


def test_fix_route(spec: Spec) -> None:
    d = evaluate(_state(make_report(stage="lint", failing_file=TESTS_FILE), spec))
    assert (d.route, d.status) == ("qa_fix", "running")


# ------------------------------------------------------------- stagnation


def test_is_stagnant_rules() -> None:
    assert not is_stagnant([_round()])
    assert is_stagnant([_round(), _round()])
    assert not is_stagnant([_round("a"), _round("b")])  # something changed
    assert not is_stagnant([_round(failing=["x"]), _round(failing=["y"])])
    assert not is_stagnant([_round(), _round(disputed=True)])  # dispute round


# ------------------------------------------------------------ best attempt


def test_score_prefers_examples_then_ratio_then_earlier_attempt() -> None:
    ex_fail = score_report(make_report(failing=[(EXAMPLES_FILE, "test_example_1")]), [], 1)
    ok_4of5 = score_report(make_report(failing=[(TESTS_FILE, "test_case_1")]), [], 2)
    ok_all = score_report(make_report(), [], 3)
    ok_all_earlier = score_report(make_report(), [], 1)
    static_fail = score_report(make_report(stage="types", failing_file=SOLUTION_FILE), [], 0)
    assert static_fail < ex_fail < ok_4of5 < ok_all < ok_all_earlier


def test_score_uses_ratio_not_raw_count() -> None:
    # 8/10 passing is worse than 5/5 passing (QA may change the test set)
    eight_of_ten = make_report(own=10, failing=[(TESTS_FILE, "test_case_1"),
                                                (TESTS_FILE, "test_case_2")])
    assert score_report(eight_of_ten, [], 1) < score_report(make_report(own=5), [], 1)


def test_score_ignores_contested() -> None:
    report = make_report(failing=[(TESTS_FILE, "test_case_1")])
    assert score_report(report, [f"{TESTS_FILE}::test_case_1"], 1)[1] == 1.0


# ------------------------------------------------------- report seen by QA


def test_qa_report_contains_only_its_own_file() -> None:
    report = make_report(failing=[(EXAMPLES_FILE, "test_example_1"), (TESTS_FILE, "test_case_1")],
                         diagnostics="Traceback in solution.py ...")
    qa = filter_report_for_qa(report)
    assert {t.file for t in qa.tests} == {TESTS_FILE}
    assert qa.diagnostics == ""
    own = filter_report_for_qa(make_report(stage="lint", failing_file=TESTS_FILE,
                                           diagnostics="F821 undefined name"))
    assert own.diagnostics == "F821 undefined name"


# ----------------------------------------------------------- dispute arbitration


def _dispute(name: str = "test_case_1", file: Any = TESTS_FILE,
             quote: str = "ties broken alphabetically") -> Dispute:
    return Dispute(test_file=file, test_name=name, reason="contradiction", spec_quote=quote)


def test_spec_contains_normalizes_whitespace_and_case(spec: Spec) -> None:
    assert spec_contains(spec, "  Ties   BROKEN alphabetically ")
    assert spec_contains(spec, "raises ValueError")
    assert not spec_contains(spec, "a sentence that is not in the spec")
    assert not spec_contains(spec, "   ")


def test_triage(spec: Spec) -> None:
    failing = {f"{TESTS_FILE}::test_case_1", f"{TESTS_FILE}::test_case_2",
               f"{EXAMPLES_FILE}::test_example_1"}
    disputes = [
        _dispute("test_case_1"),                                  # valid -> QA
        _dispute("test_case_2", quote="made-up quote"),          # quote not found
        _dispute("test_case_5"),                                  # already passing
        _dispute("test_example_1", file=EXAMPLES_FILE),          # example test
        _dispute("test_case_1"),                                  # duplicate
    ]
    trusted = triage_disputes(disputes, spec=spec, failing_keys=failing, contested=[],
                              examples_trusted=True)
    assert [d.test_name for d in trusted.to_qa] == ["test_case_1"]
    assert trusted.to_contested == []
    assert [d.test_name for d, _ in trusted.rejected] == ["test_case_2", "test_case_5",
                                                         "test_example_1"]

    untrusted = triage_disputes(disputes, spec=spec, failing_keys=failing, contested=[],
                                examples_trusted=False)
    assert [d.test_name for d in untrusted.to_contested] == ["test_example_1"]


def test_triage_skips_already_contested(spec: Spec) -> None:
    key = f"{TESTS_FILE}::test_case_1"
    t = triage_disputes([_dispute()], spec=spec, failing_keys={key}, contested=[key],
                        examples_trusted=True)
    assert (t.to_qa, t.to_contested, t.rejected) == ([], [], [])


def test_second_rejection_makes_test_contested() -> None:
    key = f"{TESTS_FILE}::test_case_1"
    reject = [DisputeResolution(test_name="test_case_1", accepted=False, reason="test is right")]
    first = apply_resolutions([_dispute()], reject, dispute_counts={}, contested=[],
                              max_disputes_per_test=2)
    assert first.dispute_counts == {key: 1} and first.contested == []
    second = apply_resolutions([_dispute()], reject, dispute_counts=first.dispute_counts,
                               contested=first.contested, max_disputes_per_test=2)
    assert second.contested == [key] and second.newly_contested == [key]


def test_accepted_and_unanswered_disputes() -> None:
    accept = [DisputeResolution(test_name="test_case_1", accepted=True, reason="fair point")]
    out = apply_resolutions([_dispute(), _dispute("test_case_2")], accept, dispute_counts={},
                            contested=[], max_disputes_per_test=2)
    assert out.accepted == [f"{TESTS_FILE}::test_case_1"]
    assert out.rejected == [f"{TESTS_FILE}::test_case_2"]  # unanswered = rejected
