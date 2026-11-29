def dedupe(items: list[int]) -> list[int]:
    seen: set[int] = set()
    result: list[int] = []
    for item in reversed(items):
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result[::-1]
