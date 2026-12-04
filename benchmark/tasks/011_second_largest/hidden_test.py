import pytest
from solution import second_largest


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        ([1, 2], 1),
        ([2, 1], 1),
        ([5, 5, 3], 3),
        ([3, 5, 5], 3),
        ([4, 1, 7, 3, 7, 6], 6),
        ([-1, -5, -3], -3),
        ([0, -2, 0, -2], -2),
        ([10, 9, 8, 7, 6, 5], 9),
        ([100, 100, 100, 99], 99),
    ],
)
def test_second_largest(numbers: list[int], expected: int) -> None:
    assert second_largest(numbers) == expected


def test_input_is_not_changed() -> None:
    numbers = [3, 1, 2]
    second_largest(numbers)
    assert numbers == [3, 1, 2]


@pytest.mark.parametrize("numbers", [[], [7], [4, 4], [-2, -2, -2]])
def test_fewer_than_two_distinct_values_raise(numbers: list[int]) -> None:
    with pytest.raises(ValueError):
        second_largest(numbers)
