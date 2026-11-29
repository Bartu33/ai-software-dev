import pytest
from solution import binary_to_int


@pytest.mark.parametrize(
    ("s", "expected"),
    [
        ("0", 0),
        ("1", 1),
        ("10", 2),
        ("1011", 11),
        ("1101", 13),
        ("11111111", 255),
        ("0011", 3),
        ("1" * 64, 2**64 - 1),
    ],
)
def test_converts(s: str, expected: int) -> None:
    assert binary_to_int(s) == expected


@pytest.mark.parametrize("s", ["", "2", "1021", "abc", "0b101", " 101", "101 ", "1_0", "-101", "+1", "1.0"])
def test_invalid_input_raises(s: str) -> None:
    with pytest.raises(ValueError):
        binary_to_int(s)
