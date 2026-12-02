import pytest
from solution import chunk


def test_even_split() -> None:
    assert chunk([1, 2, 3, 4, 5, 6], 2) == [[1, 2], [3, 4], [5, 6]]


def test_last_chunk_is_shorter() -> None:
    assert chunk([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]


def test_last_chunk_shorter_with_size_three() -> None:
    assert chunk([1, 2, 3, 4, 5, 6, 7], 3) == [[1, 2, 3], [4, 5, 6], [7]]


def test_size_one() -> None:
    assert chunk([7, 8, 9], 1) == [[7], [8], [9]]


def test_size_equal_to_length() -> None:
    assert chunk([1, 2, 3], 3) == [[1, 2, 3]]


def test_size_larger_than_length() -> None:
    assert chunk([1, 2], 5) == [[1, 2]]


def test_empty_list() -> None:
    assert chunk([], 3) == []


def test_order_is_kept() -> None:
    assert chunk([5, 3, 9, 1, 4], 2) == [[5, 3], [9, 1], [4]]


@pytest.mark.parametrize("size", [0, -1, -5])
def test_size_zero_or_less_raises(size: int) -> None:
    with pytest.raises(ValueError):
        chunk([1, 2, 3], size)
