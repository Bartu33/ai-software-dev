def free_slots(
    busy: list[tuple[int, int]], day_start: int, day_end: int, min_length: int
) -> list[tuple[int, int]]:
    if day_end <= day_start:
        raise ValueError("day_end must be after day_start")
    for start, end in busy:
        if end <= start:
            raise ValueError(f"busy interval ({start}, {end}) has no length")
    free: list[tuple[int, int]] = []
    cursor = day_start
    for start, end in sorted(busy):
        start, end = max(start, day_start), min(end, day_end)
        if start >= end:
            continue
        if start > cursor:
            free.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < day_end:
        free.append((cursor, day_end))
    return [(s, e) for s, e in free if e - s >= min_length]
