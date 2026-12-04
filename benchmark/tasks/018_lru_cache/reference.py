from collections import OrderedDict


def lru_cache_results(capacity: int, operations: list[tuple[str, int, int]]) -> list[int]:
    if capacity < 1:
        raise ValueError("capacity must be at least 1")
    cache: OrderedDict[int, int] = OrderedDict()
    results: list[int] = []
    for name, key, value in operations:
        if name == "get":
            if key in cache:
                cache.move_to_end(key)
                results.append(cache[key])
            else:
                results.append(-1)
        elif name == "put":
            if key in cache:
                cache.move_to_end(key)
            elif len(cache) >= capacity:
                cache.popitem(last=False)
            cache[key] = value
        else:
            raise ValueError(f"unknown operation {name!r}")
    return results
