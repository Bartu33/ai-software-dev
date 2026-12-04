def second_largest(numbers: list[int]) -> int:
    if len(set(numbers)) < 2:
        raise ValueError("need at least two distinct values")
    return sorted(numbers, reverse=True)[1]
