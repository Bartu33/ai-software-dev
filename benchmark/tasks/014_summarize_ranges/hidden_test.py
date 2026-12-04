import pytest
from solution import summarize_ranges


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        ([5, 1, 2, 3, 3, 7, 8], "1-3,5,7-8"),
        ([1, 2, 3], "1-3"),
        ([4], "4"),
        ([0, 2, 4], "0,2,4"),
        ([1, 2], "1-2"),
        ([9, 8, 7, 6], "6-9"),
        ([3, 3, 3], "3"),
        ([0, 1, 3, 4, 5, 7, 9, 10], "0-1,3-5,7,9-10"),
        ([10, 1, 11, 2, 12, 3], "1-3,10-12"),
        ([100, 99, 101, 50], "50,99-101"),
    ],
)
def test_summarizes(numbers: list[int], expected: str) -> None:
    assert summarize_ranges(numbers) == expected


def test_empty_list() -> None:
    assert summarize_ranges([]) == ""


def test_long_run() -> None:
    assert summarize_ranges(list(range(1000, 0, -1))) == "1-1000"
