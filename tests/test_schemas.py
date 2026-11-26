"""Spec validators: an invalid contract must never enter the graph (§4.1)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from devteam.schemas import Example, parse_signature
from devteam.testing.fakes import sample_spec


def test_sample_spec_is_valid() -> None:
    assert sample_spec().function_name == "top_words"


def test_signature_with_trailing_colon_is_accepted() -> None:
    assert parse_signature("def f(x: int) -> int:").name == "f"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"signature": "def top_words(text: str"}, "could not parse signature"),
        ({"signature": "def other(text: str) -> int"}, "does not match function_name"),
        ({"signature": "def top_words(text, k: int) -> int"}, "without type annotations"),
        ({"signature": "def top_words(text: str)"}, "no return type"),
        ({"function_name": "TopWords"}, "snake_case"),
        ({"function_name": "class"}, "snake_case"),
        ({"allowed_imports": ["os path"]}, "invalid module name"),
    ],
)
def test_invalid_contract_is_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        sample_spec(**overrides)


def test_example_must_call_the_contract_function() -> None:
    examples = [
        Example(call="other('a', 1)", expected="[]"),
        Example(call="top_words('', 1)", expected="[]"),
        Example(call="top_words('', 2)", expected="[]"),
    ]
    with pytest.raises(ValidationError, match="example 1 must be"):
        sample_spec(examples=examples)


def test_too_few_examples_and_edge_cases() -> None:
    spec = sample_spec()
    with pytest.raises(ValidationError):
        sample_spec(examples=spec.examples[:2])
    with pytest.raises(ValidationError):
        sample_spec(edge_cases=spec.edge_cases[:2])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"call": "top_words(", "expected": "[]"}, "call is not a valid"),
        ({"call": "top_words('a')"}, "exactly one of"),
        ({"call": "top_words('a')", "expected": "[]", "raises": "ValueError"}, "exactly one of"),
        ({"call": "top_words('a')", "expected": "[("}, "expected is not a valid"),
        ({"call": "top_words('a')", "raises": "Value Error"}, "exception class name"),
    ],
)
def test_invalid_example(kwargs: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Example(**kwargs)
