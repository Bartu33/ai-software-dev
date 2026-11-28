import pytest
from solution import is_palindrome


@pytest.mark.parametrize(
    "text",
    [
        "racecar",
        "RaceCar",
        "A man, a plan, a canal: Panama",
        "No 'x' in Nixon",
        "Ey Edip Adana'da pide ye",
        "12321",
        "1a2 2A1",
        "a",
    ],
)
def test_palindromes(text: str) -> None:
    assert is_palindrome(text) is True


@pytest.mark.parametrize("text", ["hello", "ab", "abca", "123 45", "Race a car", "1a2"])
def test_not_palindromes(text: str) -> None:
    assert is_palindrome(text) is False


@pytest.mark.parametrize("text", ["", "   ", "!!! ,,, ?"])
def test_text_without_letters_or_digits_is_a_palindrome(text: str) -> None:
    assert is_palindrome(text) is True
