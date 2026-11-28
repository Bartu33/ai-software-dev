import pytest
from solution import roman_to_int

_PAIRS = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
          (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]


def _to_roman(n: int) -> str:
    out = []
    for value, symbol in _PAIRS:
        while n >= value:
            out.append(symbol)
            n -= value
    return "".join(out)


@pytest.mark.parametrize(
    ("numeral", "expected"),
    [("I", 1), ("III", 3), ("IV", 4), ("IX", 9), ("XIV", 14), ("XL", 40), ("XC", 90),
     ("CD", 400), ("CM", 900), ("LVIII", 58), ("MCMXCIV", 1994), ("MMXXVI", 2026),
     ("MMMCMXCIX", 3999)],
)
def test_known_values(numeral: str, expected: int) -> None:
    assert roman_to_int(numeral) == expected


def test_every_value_from_1_to_3999() -> None:
    for n in range(1, 4000):
        assert roman_to_int(_to_roman(n)) == n


@pytest.mark.parametrize(
    "numeral",
    ["", "iv", "xiv", "IIII", "VV", "IC", "MMMM", "IIV", "XM", "VX", "LL", "DD",
     "XXXX", "CCCC", "ABC", "I V", "IVI", "IXX"],
)
def test_invalid_numerals_raise(numeral: str) -> None:
    with pytest.raises(ValueError):
        roman_to_int(numeral)
