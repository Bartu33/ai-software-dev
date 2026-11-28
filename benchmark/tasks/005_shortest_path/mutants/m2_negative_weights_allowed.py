import heapq


def shortest_path(
    graph: dict[str, dict[str, int]], start: str, goal: str
) -> tuple[int, list[str]] | None:
    if start not in graph or goal not in graph:
        raise ValueError("start and goal must be nodes of the graph")

    dist = {start: 0}
    previous: dict[str, str] = {}
    heap = [(0, start)]
    done: set[str] = set()
    while heap:
        d, node = heapq.heappop(heap)
        if node in done:
            continue
        if node == goal:
            break
        done.add(node)
        for neighbor, weight in graph.get(node, {}).items():
            candidate = d + weight
            if neighbor not in dist or candidate < dist[neighbor]:
                dist[neighbor] = candidate
                previous[neighbor] = node
                heapq.heappush(heap, (candidate, neighbor))

    if goal not in dist:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(previous[path[-1]])
    path.reverse()
    return dist[goal], path
