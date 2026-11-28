import re

_STANDARD = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")
_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman_to_int(s: str) -> int:
    if not s or _STANDARD.fullmatch(s) is None:
        raise ValueError(f"not a standard Roman numeral: {s!r}")
    return sum(_VALUES[char] for char in s)
