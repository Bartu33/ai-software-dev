def chunk(items: list[int], size: int) -> list[list[int]]:
    if size <= 0:
        raise ValueError(f"size must be positive, got {size}")
    return [items[i : i + size] for i in range(0, len(items) - size + 1, size)]
