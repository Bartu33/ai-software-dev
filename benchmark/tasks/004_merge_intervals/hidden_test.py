import pytest
from solution import merge_intervals


def test_empty_list() -> None:
    assert merge_intervals([]) == []


def test_single_interval() -> None:
    assert merge_intervals([(1, 3)]) == [(1, 3)]


def test_overlapping_and_separate() -> None:
    assert merge_intervals([(1, 3), (2, 6), (8, 10), (15, 18)]) == [(1, 6), (8, 10), (15, 18)]


def test_input_in_any_order() -> None:
    assert merge_intervals([(8, 10), (15, 18), (1, 3), (2, 6)]) == [(1, 6), (8, 10), (15, 18)]


def test_touching_intervals_are_merged() -> None:
    assert merge_intervals([(1, 3), (3, 5)]) == [(1, 5)]


def test_contained_intervals_keep_the_outer_end() -> None:
    assert merge_intervals([(1, 10), (2, 3), (4, 5)]) == [(1, 10)]


def test_separate_intervals_stay_separate() -> None:
    assert merge_intervals([(4, 5), (1, 2)]) == [(1, 2), (4, 5)]


def test_chain_of_overlaps() -> None:
    assert merge_intervals([(5, 7), (1, 2), (2, 4), (4, 6)]) == [(1, 7)]


def test_negative_numbers() -> None:
    assert merge_intervals([(-2, 3), (-5, -1)]) == [(-5, 3)]


def test_zero_length_interval() -> None:
    assert merge_intervals([(2, 4), (2, 2), (7, 7)]) == [(2, 4), (7, 7)]


def test_duplicates() -> None:
    assert merge_intervals([(1, 4), (1, 4)]) == [(1, 4)]


def test_start_greater_than_end_raises() -> None:
    with pytest.raises(ValueError):
        merge_intervals([(1, 3), (5, 4)])
