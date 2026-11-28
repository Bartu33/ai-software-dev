import pytest
from solution import clamp


@pytest.mark.parametrize(
    ("value", "low", "high", "expected"),
    [(5, 0, 10, 5), (-3, 0, 10, 0), (42, 0, 10, 10), (0, 0, 10, 0), (10, 0, 10, 10),
     (7, 7, 7, 7)],
)
def test_clamp(value: int, low: int, high: int, expected: int) -> None:
    assert clamp(value, low, high) == expected


def test_low_greater_than_high_raises() -> None:
    with pytest.raises(ValueError):
        clamp(1, 5, 2)
