import pytest
from solution import top_words


def test_most_frequent_first() -> None:
    assert top_words("b a b c b a", 2) == [("b", 3), ("a", 2)]


def test_ties_are_alphabetical() -> None:
    assert top_words("pear apple fig", 3) == [("apple", 1), ("fig", 1), ("pear", 1)]


def test_ties_after_higher_counts() -> None:
    assert top_words("z z y x w", 4) == [("z", 2), ("w", 1), ("x", 1), ("y", 1)]


def test_case_insensitive_and_lowercase_output() -> None:
    assert top_words("The the THE Cat", 2) == [("the", 3), ("cat", 1)]


def test_any_whitespace_separates_words() -> None:
    assert top_words("a\tb\n\na  b a", 5) == [("a", 3), ("b", 2)]


def test_k_larger_than_distinct_words_returns_all() -> None:
    assert top_words("x y x", 10) == [("x", 2), ("y", 1)]


def test_k_zero_returns_empty_list() -> None:
    assert top_words("x y", 0) == []


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_text_without_words(text: str) -> None:
    assert top_words(text, 3) == []


def test_negative_k_raises() -> None:
    with pytest.raises(ValueError):
        top_words("a b", -1)
