def summarize_ranges(numbers: list[int]) -> str:
    values = sorted(set(numbers))
    parts: list[str] = []
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and values[j + 1] == values[j] + 1:
            j += 1
        if i == j:
            parts.append(str(values[i]))
        elif j == i + 1:
            parts += [str(values[i]), str(values[j])]
        else:
            parts.append(f"{values[i]}-{values[j]}")
        i = j + 1
    return ",".join(parts)
