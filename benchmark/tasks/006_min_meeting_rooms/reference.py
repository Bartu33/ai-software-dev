import heapq


def min_meeting_rooms(meetings: list[tuple[int, int]]) -> int:
    for start, end in meetings:
        if end <= start:
            raise ValueError(f"a meeting must end after it starts: {(start, end)}")
    ends: list[int] = []  # end times of the meetings in the rooms in use
    for start, end in sorted(meetings):
        if ends and ends[0] <= start:
            heapq.heapreplace(ends, end)
        else:
            heapq.heappush(ends, end)
    return len(ends)
