import pytest
from solution import evaluate


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("0", 0),
        ("42", 42),
        ("1+2", 3),
        ("2+3*4", 14),
        ("2*3+4", 10),
        ("(2+3)*4", 20),
        ("10-3-2", 5),
        ("10-(3-2)", 9),
        ("2*3*4", 24),
        ("1-2", -1),
        ("2-3*4+5", -5),
        ("((7))", 7),
        ("3*(4+5)*2", 54),
        ("100-2*(3+4)-1", 85),
        ("12345*0+1", 1),
    ],
)
def test_evaluates(expression: str, expected: int) -> None:
    assert evaluate(expression) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [(" 1 + 2 ", 3), ("2 * ( 3 + 4 )", 14), ("  8-3 ", 5)],
)
def test_spaces_are_ignored(expression: str, expected: int) -> None:
    assert evaluate(expression) == expected


@pytest.mark.parametrize(
    "expression",
    ["", "   ", "1+", "*2", "1++2", "(1+2", "1+2)", ")(", "()", "1 2", "2/1", "1+a", "(1)(2)"],
)
def test_malformed_expression_raises(expression: str) -> None:
    with pytest.raises(ValueError):
        evaluate(expression)
