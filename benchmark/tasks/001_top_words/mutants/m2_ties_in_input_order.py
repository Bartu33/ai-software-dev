from collections import Counter


def top_words(text: str, k: int) -> list[tuple[str, int]]:
    if k < 0:
        raise ValueError("k must not be negative")
    counts = Counter(text.lower().split())
    return counts.most_common(k)
