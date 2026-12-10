"""Tests for tools/bench_report.py (loaded from its file, it is not a package)."""

import importlib.util
import sys
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "tools" / "bench_report.py"
spec = importlib.util.spec_from_file_location("bench_report", PATH)
assert spec and spec.loader
bench_report = importlib.util.module_from_spec(spec)
sys.modules["bench_report"] = bench_report
spec.loader.exec_module(bench_report)


@pytest.mark.parametrize("n", range(1, 301))
def test_wilson_interval_contains_the_rate(n: int) -> None:
    for k in {0, n // 2, n - 1, n}:
        lo, hi = bench_report.wilson(k, n)
        assert 0.0 <= lo <= k / n <= hi <= 1.0


def test_wilson_all_passed_reaches_one() -> None:
    # 60/60 used to give 0.9999999999999999 and a negative error bar in the chart.
    assert bench_report.wilson(60, 60)[1] == 1.0
    assert bench_report.wilson(0, 0) == (0.0, 0.0)
