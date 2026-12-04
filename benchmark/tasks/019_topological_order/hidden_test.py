import pytest
from solution import topological_order


def test_chain() -> None:
    assert topological_order({"c": ["b"], "b": ["a"], "a": []}) == ["a", "b", "c"]


def test_independent_tasks_are_alphabetical() -> None:
    assert topological_order({"z": [], "m": [], "a": []}) == ["a", "m", "z"]


def test_smallest_ready_task_comes_next() -> None:
    assert topological_order({"b": [], "z": [], "a": ["b"]}) == ["b", "a", "z"]


def test_diamond() -> None:
    deps = {"d": ["b", "c"], "b": ["a"], "c": ["a"], "a": []}
    assert topological_order(deps) == ["a", "b", "c", "d"]


def test_build_example() -> None:
    deps = {
        "deploy": ["test", "package"],
        "package": ["compile"],
        "test": ["compile"],
        "compile": ["fetch"],
        "docs": [],
    }
    assert topological_order(deps) == ["docs", "fetch", "compile", "package", "test", "deploy"]


def test_task_only_named_as_dependency_is_included() -> None:
    assert topological_order({"b": ["a"]}) == ["a", "b"]
    assert topological_order({"x": ["y", "w"]}) == ["w", "y", "x"]


def test_duplicate_dependency_is_fine() -> None:
    assert topological_order({"b": ["a", "a"], "a": []}) == ["a", "b"]


def test_empty() -> None:
    assert topological_order({}) == []


def test_result_respects_every_dependency() -> None:
    deps = {f"t{i:02d}": [f"t{j:02d}" for j in range(i) if (i * j) % 7 == 3] for i in range(30)}
    order = topological_order(deps)
    assert sorted(order) == sorted(deps)
    position = {task: n for n, task in enumerate(order)}
    for task, needs in deps.items():
        for need in needs:
            assert position[need] < position[task]


@pytest.mark.parametrize(
    "deps",
    [
        {"a": ["a"]},
        {"a": ["b"], "b": ["a"]},
        {"a": ["b"], "b": ["c"], "c": ["a"]},
        {"start": [], "a": ["start", "c"], "b": ["a"], "c": ["b"]},
    ],
)
def test_cycle_raises(deps: dict[str, list[str]]) -> None:
    with pytest.raises(ValueError):
        topological_order(deps)
