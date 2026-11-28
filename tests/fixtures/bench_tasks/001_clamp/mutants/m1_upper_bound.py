def clamp(value: int, low: int, high: int) -> int:
    if low > high:
        raise ValueError("low must not be greater than high")
    return max(low, min(value, high - 1))
