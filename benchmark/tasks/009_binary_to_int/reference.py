def binary_to_int(s: str) -> int:
    if not s or any(c not in "01" for c in s):
        raise ValueError(f"not a binary string: {s!r}")
    value = 0
    for c in s:
        value = value * 2 + (c == "1")
    return value
