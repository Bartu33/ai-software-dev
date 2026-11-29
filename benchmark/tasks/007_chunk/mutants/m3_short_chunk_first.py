def chunk(items: list[int], size: int) -> list[list[int]]:
    if size <= 0:
        raise ValueError(f"size must be positive, got {size}")
    first = len(items) % size or size
    chunks = [items[:first]] if items else []
    return chunks + [items[i : i + size] for i in range(first, len(items), size)]
