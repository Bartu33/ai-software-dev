_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman_to_int(s: str) -> int:
    if not s or any(char not in _VALUES for char in s):
        raise ValueError(f"not a Roman numeral: {s!r}")
    total = 0
    for i, char in enumerate(s):
        value = _VALUES[char]
        if i + 1 < len(s) and value < _VALUES[s[i + 1]]:
            total -= value
        else:
            total += value
    return total
