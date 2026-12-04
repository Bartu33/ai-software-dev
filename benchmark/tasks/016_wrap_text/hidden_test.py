import pytest
from solution import wrap_text


def test_wraps_greedily() -> None:
    text = "the quick brown fox jumps over the lazy dog"
    assert wrap_text(text, 10) == ["the quick", "brown fox", "jumps over", "the lazy", "dog"]


def test_a_line_may_be_exactly_width_long() -> None:
    assert wrap_text("aaa bbb ccc", 7) == ["aaa bbb", "ccc"]
    assert wrap_text("ab cd", 5) == ["ab cd"]


def test_everything_fits_on_one_line() -> None:
    assert wrap_text("hello world", 50) == ["hello world"]


def test_whitespace_is_collapsed() -> None:
    assert wrap_text("  hello \n\t world  again ", 11) == ["hello world", "again"]


def test_long_word_is_not_broken() -> None:
    assert wrap_text("a supercalifragilistic word", 6) == ["a", "supercalifragilistic", "word"]
    assert wrap_text("abcdefgh", 3) == ["abcdefgh"]


def test_width_one() -> None:
    assert wrap_text("a b c", 1) == ["a", "b", "c"]


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_no_words(text: str) -> None:
    assert wrap_text(text, 5) == []


def test_no_line_is_longer_than_width_unless_it_is_one_word() -> None:
    text = " ".join(["lorem", "ipsum", "dolor", "sit", "amet", "consectetur", "adipiscing", "elit"] * 5)
    lines = wrap_text(text, 17)
    assert " ".join(lines) == text
    for line in lines:
        assert len(line) <= 17 or " " not in line
    for first, second in zip(lines, lines[1:]):
        assert len(first) + 1 + len(second.split(" ")[0]) > 17


@pytest.mark.parametrize("width", [0, -1, -10])
def test_width_less_than_one_raises(width: int) -> None:
    with pytest.raises(ValueError):
        wrap_text("some text", width)
