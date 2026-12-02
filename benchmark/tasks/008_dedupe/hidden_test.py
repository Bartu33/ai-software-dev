from solution import dedupe


def test_empty_list() -> None:
    assert dedupe([]) == []


def test_no_duplicates_is_unchanged() -> None:
    assert dedupe([3, 1, 2]) == [3, 1, 2]


def test_adjacent_duplicates() -> None:
    assert dedupe([1, 1, 2, 2, 3]) == [1, 2, 3]


def test_first_occurrence_order_is_kept() -> None:
    assert dedupe([3, 1, 3, 2, 1]) == [3, 1, 2]


def test_non_adjacent_duplicates() -> None:
    assert dedupe([1, 2, 1, 2, 1]) == [1, 2]


def test_all_the_same() -> None:
    assert dedupe([7, 7, 7, 7]) == [7]


def test_negative_numbers_and_zero() -> None:
    assert dedupe([0, -1, 5, -1, 0, 5]) == [0, -1, 5]


def test_unsorted_input_is_not_sorted() -> None:
    assert dedupe([9, 4, 9, 1, 4]) == [9, 4, 1]
