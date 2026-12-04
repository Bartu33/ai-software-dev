import pytest
from solution import parse_duration


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("45s", 45),
        ("1m", 60),
        ("1h", 3600),
        ("1h30m", 5400),
        ("2h5s", 7205),
        ("1h1m1s", 3661),
        ("90m", 5400),
        ("0s", 0),
        ("0h0m0s", 0),
        ("10m15s", 615),
        ("100h", 360000),
    ],
)
def test_parses(text: str, expected: int) -> None:
    assert parse_duration(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "h", "1", "10", "1x", "1d", "m30", "30m1h", "1s1m", "1h1h", "5m5m", "1h 30m",
     " 1h", "-1h", "1.5h", "1H"],
)
def test_invalid_duration_raises(text: str) -> None:
    with pytest.raises(ValueError):
        parse_duration(text)
