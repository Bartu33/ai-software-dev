import pytest
from solution import min_meeting_rooms


def test_no_meetings() -> None:
    assert min_meeting_rooms([]) == 0


def test_one_meeting() -> None:
    assert min_meeting_rooms([(0, 30)]) == 1


def test_classic_example() -> None:
    assert min_meeting_rooms([(0, 30), (5, 10), (15, 20)]) == 2


def test_input_in_any_order() -> None:
    assert min_meeting_rooms([(15, 20), (0, 30), (5, 10)]) == 2


def test_separate_meetings_share_a_room() -> None:
    assert min_meeting_rooms([(7, 10), (2, 4)]) == 1


def test_back_to_back_meetings_share_a_room() -> None:
    assert min_meeting_rooms([(1, 5), (5, 10), (10, 15)]) == 1


def test_all_overlapping() -> None:
    assert min_meeting_rooms([(1, 10), (2, 9), (3, 8)]) == 3


def test_same_start_times() -> None:
    assert min_meeting_rooms([(1, 4), (1, 4), (1, 4)]) == 3


def test_rooms_are_reused() -> None:
    assert min_meeting_rooms([(1, 4), (2, 5), (4, 6), (5, 7)]) == 2


def test_long_meeting_with_short_ones() -> None:
    assert min_meeting_rooms([(0, 10), (1, 2), (3, 4), (5, 6)]) == 2


def test_peak_in_the_middle() -> None:
    meetings = [(0, 5), (6, 20), (8, 12), (9, 11), (13, 15), (21, 30)]
    assert min_meeting_rooms(meetings) == 3


def test_many_meetings() -> None:
    back_to_back = [(i, i + 1) for i in range(5000)]
    assert min_meeting_rooms(back_to_back) == 1
    nested = [(i, 10_000 - i) for i in range(1000)]
    assert min_meeting_rooms(nested) == 1000


@pytest.mark.parametrize("bad", [(5, 5), (6, 5)])
def test_end_not_after_start_raises(bad: tuple[int, int]) -> None:
    with pytest.raises(ValueError):
        min_meeting_rooms([(0, 1), bad])
