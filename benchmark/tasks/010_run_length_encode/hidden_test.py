import pytest
from solution import run_length_encode


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("aaabcc", "a3b1c2"),
        ("a", "a1"),
        ("abc", "a1b1c1"),
        ("zzzz", "z4"),
        ("aabbaa", "a2b2a2"),
        ("aA", "a1A1"),
        ("  x", " 2x1"),
        ("xyyyyyyyyyyyz", "x1y11z1"),
    ],
)
def test_encodes(text: str, expected: str) -> None:
    assert run_length_encode(text) == expected


def test_empty_string() -> None:
    assert run_length_encode("") == ""


def test_runs_longer_than_nine() -> None:
    assert run_length_encode("b" * 25) == "b25"
