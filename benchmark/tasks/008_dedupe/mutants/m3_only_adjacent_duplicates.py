def dedupe(items: list[int]) -> list[int]:
    result: list[int] = []
    for item in items:
        if not result or result[-1] != item:
            result.append(item)
    return result
