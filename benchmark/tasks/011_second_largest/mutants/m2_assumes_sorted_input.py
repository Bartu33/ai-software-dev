def second_largest(numbers: list[int]) -> int:
    distinct = list(dict.fromkeys(numbers))
    if len(distinct) < 2:
        raise ValueError("need at least two distinct values")
    return distinct[-2]
