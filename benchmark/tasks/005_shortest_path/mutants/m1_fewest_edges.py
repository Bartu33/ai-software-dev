from collections import deque


def shortest_path(
    graph: dict[str, dict[str, int]], start: str, goal: str
) -> tuple[int, list[str]] | None:
    if start not in graph or goal not in graph:
        raise ValueError("start and goal must be nodes of the graph")
    if any(weight < 0 for edges in graph.values() for weight in edges.values()):
        raise ValueError("edge weights must not be negative")

    # Bug: breadth-first search finds the path with the fewest edges, not the shortest.
    previous: dict[str, str] = {}
    seen = {start}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            break
        for neighbor in graph.get(node, {}):
            if neighbor not in seen:
                seen.add(neighbor)
                previous[neighbor] = node
                queue.append(neighbor)
    if goal not in seen:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(previous[path[-1]])
    path.reverse()
    total = sum(graph[a][b] for a, b in zip(path, path[1:]))
    return total, path
