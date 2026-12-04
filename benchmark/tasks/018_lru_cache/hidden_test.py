import pytest
from solution import lru_cache_results


def test_classic_sequence() -> None:
    ops = [("put", 1, 1), ("put", 2, 2), ("get", 1, 0), ("put", 3, 3), ("get", 2, 0),
           ("put", 4, 4), ("get", 1, 0), ("get", 3, 0), ("get", 4, 0)]
    assert lru_cache_results(2, ops) == [1, -1, -1, 3, 4]


def test_get_refreshes_recency() -> None:
    ops = [("put", 1, 10), ("put", 2, 20), ("get", 1, 0), ("put", 3, 30),
           ("get", 1, 0), ("get", 2, 0), ("get", 3, 0)]
    assert lru_cache_results(2, ops) == [10, 10, -1, 30]


def test_put_of_existing_key_updates_value_and_recency() -> None:
    ops = [("put", 1, 10), ("put", 2, 20), ("put", 1, 11), ("put", 3, 30),
           ("get", 1, 0), ("get", 2, 0), ("get", 3, 0)]
    assert lru_cache_results(2, ops) == [11, -1, 30]


def test_put_of_existing_key_into_full_cache_evicts_nothing() -> None:
    ops = [("put", 1, 1), ("put", 2, 2), ("put", 2, 22), ("get", 1, 0), ("get", 2, 0)]
    assert lru_cache_results(2, ops) == [1, 22]


def test_get_of_missing_key_changes_nothing() -> None:
    ops = [("put", 1, 1), ("put", 2, 2), ("get", 9, 0), ("put", 3, 3),
           ("get", 1, 0), ("get", 2, 0), ("get", 3, 0)]
    assert lru_cache_results(2, ops) == [-1, -1, 2, 3]


def test_capacity_one() -> None:
    ops = [("put", 1, 1), ("get", 1, 0), ("put", 2, 2), ("get", 1, 0), ("get", 2, 0)]
    assert lru_cache_results(1, ops) == [1, -1, 2]


def test_large_capacity_keeps_everything() -> None:
    ops = [("put", k, k * k) for k in range(50)] + [("get", k, 0) for k in range(50)]
    assert lru_cache_results(100, ops) == [k * k for k in range(50)]


def test_evicts_in_least_recently_used_order() -> None:
    ops = [("put", 1, 1), ("put", 2, 2), ("put", 3, 3), ("get", 1, 0), ("get", 2, 0),
           ("put", 4, 4), ("put", 5, 5),
           ("get", 3, 0), ("get", 1, 0), ("get", 2, 0), ("get", 4, 0), ("get", 5, 0)]
    assert lru_cache_results(3, ops) == [1, 2, -1, -1, 2, 4, 5]


def test_stored_value_can_be_minus_one_or_zero() -> None:
    ops = [("put", 1, 0), ("put", 2, -1), ("get", 1, 0), ("get", 2, 0)]
    assert lru_cache_results(2, ops) == [0, -1]


def test_no_operations() -> None:
    assert lru_cache_results(3, []) == []


@pytest.mark.parametrize("capacity", [0, -1])
def test_capacity_less_than_one_raises(capacity: int) -> None:
    with pytest.raises(ValueError):
        lru_cache_results(capacity, [("put", 1, 1)])


def test_unknown_operation_raises() -> None:
    with pytest.raises(ValueError):
        lru_cache_results(2, [("put", 1, 1), ("delete", 1, 0)])
