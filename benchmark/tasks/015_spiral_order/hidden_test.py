import pytest
from solution import spiral_order


@pytest.mark.parametrize(
    ("matrix", "expected"),
    [
        ([[1]], [1]),
        ([[1, 2], [3, 4]], [1, 2, 4, 3]),
        ([[1, 2, 3], [4, 5, 6], [7, 8, 9]], [1, 2, 3, 6, 9, 8, 7, 4, 5]),
        ([[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12]],
         [1, 2, 3, 4, 8, 12, 11, 10, 9, 5, 6, 7]),
        ([[1, 2, 3, 4]], [1, 2, 3, 4]),
        ([[1], [2], [3]], [1, 2, 3]),
        ([[1, 2], [3, 4], [5, 6]], [1, 2, 4, 6, 5, 3]),
        ([[1, 2, 3], [4, 5, 6]], [1, 2, 3, 6, 5, 4]),
        ([[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16]],
         [1, 2, 3, 4, 8, 12, 16, 15, 14, 13, 9, 5, 6, 7, 11, 10]),
        ([[1, 2, 3], [4, 5, 6], [7, 8, 9], [10, 11, 12]],
         [1, 2, 3, 6, 9, 12, 11, 10, 7, 4, 5, 8]),
    ],
)
def test_spiral(matrix: list[list[int]], expected: list[int]) -> None:
    assert spiral_order(matrix) == expected


@pytest.mark.parametrize("matrix", [[], [[]], [[], []]])
def test_empty_matrix(matrix: list[list[int]]) -> None:
    assert spiral_order(matrix) == []


def test_matrix_is_not_changed() -> None:
    matrix = [[1, 2], [3, 4]]
    spiral_order(matrix)
    assert matrix == [[1, 2], [3, 4]]


def test_every_element_once() -> None:
    matrix = [[r * 7 + c for c in range(7)] for r in range(5)]
    result = spiral_order(matrix)
    assert sorted(result) == list(range(35))
    assert result[:7] == list(range(7))
