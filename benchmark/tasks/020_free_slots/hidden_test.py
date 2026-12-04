import pytest
from solution import free_slots


def test_no_busy_intervals() -> None:
    assert free_slots([], 540, 1020, 30) == [(540, 1020)]


def test_gaps_between_meetings() -> None:
    busy = [(600, 660), (720, 780)]
    assert free_slots(busy, 540, 1020, 30) == [(540, 600), (660, 720), (780, 1020)]


def test_unsorted_and_overlapping() -> None:
    busy = [(800, 900), (600, 700), (650, 750), (880, 950)]
    assert free_slots(busy, 540, 1020, 1) == [(540, 600), (750, 800), (950, 1020)]


def test_interval_inside_another() -> None:
    busy = [(600, 900), (650, 700)]
    assert free_slots(busy, 540, 1020, 1) == [(540, 600), (900, 1020)]


def test_touching_intervals_leave_no_gap() -> None:
    busy = [(600, 660), (660, 720)]
    assert free_slots(busy, 540, 1020, 1) == [(540, 600), (720, 1020)]


def test_slot_of_exactly_min_length_is_kept() -> None:
    busy = [(600, 660), (690, 720)]
    assert free_slots(busy, 540, 1020, 30) == [(540, 600), (660, 690), (720, 1020)]


def test_short_slots_are_dropped() -> None:
    busy = [(600, 660), (680, 720)]
    assert free_slots(busy, 540, 1020, 30) == [(540, 600), (720, 1020)]


def test_busy_parts_outside_the_day_are_ignored() -> None:
    busy = [(400, 560), (1000, 1200), (100, 200), (1100, 1300)]
    assert free_slots(busy, 540, 1020, 1) == [(560, 1000)]


def test_busy_all_day() -> None:
    assert free_slots([(500, 1100)], 540, 1020, 1) == []
    assert free_slots([(540, 1020)], 540, 1020, 1) == []


def test_busy_at_the_edges_of_the_day() -> None:
    busy = [(540, 600), (960, 1020)]
    assert free_slots(busy, 540, 1020, 1) == [(600, 960)]


def test_input_is_not_changed() -> None:
    busy = [(700, 800), (600, 650)]
    free_slots(busy, 540, 1020, 1)
    assert busy == [(700, 800), (600, 650)]


@pytest.mark.parametrize("busy", [[(600, 600)], [(700, 650)], [(600, 660), (800, 799)]])
def test_busy_interval_without_length_raises(busy: list[tuple[int, int]]) -> None:
    with pytest.raises(ValueError):
        free_slots(busy, 540, 1020, 1)


@pytest.mark.parametrize(("day_start", "day_end"), [(600, 600), (700, 600)])
def test_empty_day_raises(day_start: int, day_end: int) -> None:
    with pytest.raises(ValueError):
        free_slots([], day_start, day_end, 1)
