import heapq


def topological_order(dependencies: dict[str, list[str]]) -> list[str]:
    needs: dict[str, set[str]] = {}
    for task, deps in dependencies.items():
        needs.setdefault(task, set()).update(deps)
        for dep in deps:
            needs.setdefault(dep, set())
    dependents: dict[str, list[str]] = {task: [] for task in needs}
    for task, deps in needs.items():
        for dep in deps:
            dependents[dep].append(task)
    waiting = {task: len(deps) for task, deps in needs.items()}
    ready = [task for task, n in waiting.items() if n == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        task = heapq.heappop(ready)
        order.append(task)
        for nxt in dependents[task]:
            waiting[nxt] -= 1
            if waiting[nxt] == 0:
                heapq.heappush(ready, nxt)
    if len(order) != len(needs):
        raise ValueError("the dependencies contain a cycle")
    return order
