def run_length_encode(text: str) -> str:
    counts: dict[str, int] = {}
    for char in text:
        counts[char] = counts.get(char, 0) + 1
    return "".join(f"{char}{n}" for char, n in counts.items())
