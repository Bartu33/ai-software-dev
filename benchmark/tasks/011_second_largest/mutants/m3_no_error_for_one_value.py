def second_largest(numbers: list[int]) -> int:
    if not numbers:
        raise ValueError("empty list")
    distinct = sorted(set(numbers), reverse=True)
    return distinct[1] if len(distinct) > 1 else distinct[0]
