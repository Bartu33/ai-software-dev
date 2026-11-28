import pytest
from solution import shortest_path


def test_two_step_path_beats_direct_edge() -> None:
    graph = {"A": {"B": 1, "C": 5}, "B": {"C": 2}, "C": {}}
    assert shortest_path(graph, "A", "C") == (3, ["A", "B", "C"])


def test_cheap_first_edge_is_not_enough() -> None:
    # Greedy or fewest-edges strategies pick A-B-D; the shortest path is A-C-D.
    graph = {"A": {"B": 1, "C": 4}, "B": {"D": 10}, "C": {"D": 1}, "D": {}}
    assert shortest_path(graph, "A", "D") == (5, ["A", "C", "D"])


def test_more_edges_can_be_shorter() -> None:
    graph = {"A": {"E": 10, "B": 1}, "B": {"C": 1}, "C": {"D": 1}, "D": {"E": 1}, "E": {}}
    assert shortest_path(graph, "A", "E") == (4, ["A", "B", "C", "D", "E"])


def test_larger_graph() -> None:
    graph = {
        "s": {"a": 7, "b": 9, "f": 14},
        "a": {"b": 10, "c": 15},
        "b": {"c": 11, "f": 2},
        "c": {"e": 6},
        "f": {"e": 9},
        "e": {},
    }
    assert shortest_path(graph, "s", "e") == (20, ["s", "b", "f", "e"])


def test_start_equals_goal() -> None:
    graph = {"A": {"B": 3}, "B": {}}
    assert shortest_path(graph, "A", "A") == (0, ["A"])


def test_zero_weight_edges() -> None:
    graph = {"A": {"B": 0, "C": 1}, "B": {"C": 0}, "C": {}}
    assert shortest_path(graph, "A", "C") == (0, ["A", "B", "C"])


def test_cycles_are_handled() -> None:
    graph = {"A": {"B": 1}, "B": {"A": 1, "C": 1}, "C": {"B": 1}}
    assert shortest_path(graph, "A", "C") == (2, ["A", "B", "C"])


def test_unreachable_goal_returns_none() -> None:
    graph = {"A": {"B": 1}, "B": {}, "C": {}}
    assert shortest_path(graph, "A", "C") is None


def test_edges_are_directed() -> None:
    graph = {"A": {"B": 1}, "B": {}}
    assert shortest_path(graph, "B", "A") is None


def test_long_chain() -> None:
    nodes = [f"n{i}" for i in range(2000)]
    graph: dict[str, dict[str, int]] = {name: {} for name in nodes}
    for a, b in zip(nodes, nodes[1:]):
        graph[a][b] = 1
    result = shortest_path(graph, "n0", "n1999")
    assert result is not None
    assert result[0] == 1999 and result[1] == nodes


@pytest.mark.parametrize(("start", "goal"), [("X", "A"), ("A", "X")])
def test_unknown_start_or_goal_raises(start: str, goal: str) -> None:
    with pytest.raises(ValueError):
        shortest_path({"A": {}}, start, goal)


def test_negative_weight_raises_even_off_the_path() -> None:
    graph = {"A": {"B": 1}, "B": {}, "C": {"A": -1}}
    with pytest.raises(ValueError):
        shortest_path(graph, "A", "B")
