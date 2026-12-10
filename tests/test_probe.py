"""Structured output probe on fake models: method order, first success, the try rule, CSV."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import SystemMessage
from pydantic import BaseModel

from devteam.llm.factory import ModelFactory
from devteam.llm.probe import (
    PROBE_SPEC,
    ProbeCell,
    ProbeTry,
    format_table,
    probe_cell,
    probe_models,
    run_probe,
    schema_cases,
    write_csv,
)
from devteam.schemas import CodeArtifact, TestArtifact
from devteam.settings import Settings
from tests.agent_fakes import api_keys, raw

GOOD_CODE = "def fibonacci(n: int) -> int:\n    return n\n"
GOOD_TESTS = (
    "from solution import fibonacci\n\n\n"
    "def test_zero() -> None:\n    assert fibonacci(0) == 0\n"
)
COVERAGE = {e.description: ["test_zero"] for e in PROBE_SPEC.edge_cases}


def ok(value: BaseModel) -> dict[str, Any]:
    return {"raw": raw(value.model_dump_json()), "parsed": value, "parsing_error": None}


def bad(error: str = "Invalid JSON") -> dict[str, Any]:
    return {"raw": raw("{"), "parsed": None, "parsing_error": ValueError(error)}


class MethodModel:
    """A fake chat model with one script per structured output method."""

    def __init__(self, answers: dict[str, list[Any]] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[tuple[str, list[Any]]] = []

    def invoke(self, input: Any) -> Any:
        raise AssertionError("the probe only makes structured calls")

    def with_structured_output(self, schema: Any, *, method: str, **kwargs: Any) -> Any:
        model = self

        class Runnable:
            def invoke(self, input: Any) -> Any:
                model.calls.append((method, list(input)))
                script = model.answers.get(method, [])
                if not script:
                    raise AssertionError(f"no scripted answer left for {method}")
                item = script.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item

        return Runnable()

    def methods(self) -> list[str]:
        return [m for m, _ in self.calls]


def make_factory(models: dict[str, MethodModel]) -> ModelFactory:
    def entry(key: str, family: str, max_tokens: int) -> dict[str, Any]:
        provider, model = key.split(":", 1)
        return {"provider": provider, "model": model, "family": family,
                "max_tokens": max_tokens}

    settings = Settings.model_validate({
        "models": {
            "analyst": [entry("groq:m1", "f1", 1000)],
            "developer": [entry("deepseek:m2", "f2", 4000), entry("groq:m1", "f1", 3000)],
            "qa": [entry("groq:m1", "f1", 3500)],
        }
    })
    built: list[dict[str, Any]] = []

    def init(model: str, **kwargs: Any) -> MethodModel:
        built.append({"model": model, **kwargs})
        return models.setdefault(model, MethodModel())

    factory = ModelFactory(settings, api_keys(), init=init, sleep=lambda _: None)
    factory.built = built  # type: ignore[attr-defined]
    return factory


def test_probe_models_lists_each_model_once_in_config_order() -> None:
    factory = make_factory({})
    assert probe_models(factory.settings.models) == ["groq:m1", "deepseek:m2"]


def test_stops_at_the_first_method_that_works() -> None:
    model = MethodModel({
        "json_schema": [bad()],
        "function_calling": [ok(PROBE_SPEC), ok(PROBE_SPEC)],
    })
    factory = make_factory({"groq:m1": model})
    cell = probe_cell(factory, "groq:m1", schema_cases()["spec"])
    assert cell.method == "function_calling"
    assert model.methods() == ["json_schema", "function_calling", "function_calling"]
    assert "json_mode" not in model.methods()
    assert cell.errors().startswith("json_schema: the answer does not match the schema")


def test_every_try_must_pass() -> None:
    model = MethodModel({
        "json_schema": [ok(PROBE_SPEC), bad("second try broke")],
        "function_calling": [ok(PROBE_SPEC), ok(PROBE_SPEC)],
    })
    cell = probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["spec"])
    assert cell.method == "function_calling"
    assert [(t.method, t.attempt, t.ok) for t in cell.tries] == [
        ("json_schema", 1, True), ("json_schema", 2, False),
        ("function_calling", 1, True), ("function_calling", 2, True),
    ]


def test_a_failed_first_try_skips_the_second() -> None:
    model = MethodModel({
        "json_schema": [bad()],
        "function_calling": [bad()],
        "json_mode": [bad()],
    })
    cell = probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["spec"],
                      tries=3)
    assert cell.method is None
    assert model.methods() == ["json_schema", "function_calling", "json_mode"]


def test_agent_checks_count_as_failures() -> None:
    wrong_name = CodeArtifact(code="def fib(n: int) -> int:\n    return n\n", notes="")
    good = CodeArtifact(code=GOOD_CODE, notes="")
    model = MethodModel({"json_schema": [ok(wrong_name)], "function_calling": [ok(good)] * 2})
    cell = probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["code"])
    assert cell.method == "function_calling"
    assert "must define `def fibonacci(...)`" in cell.tries[0].error


def test_coverage_map_is_checked_for_the_test_schema() -> None:
    no_map = TestArtifact(code=GOOD_TESTS)
    good = TestArtifact(code=GOOD_TESTS, coverage_map=COVERAGE)
    model = MethodModel({"json_schema": [ok(no_map)], "function_calling": [ok(good)] * 2})
    cell = probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["tests"])
    assert cell.method == "function_calling"
    assert "coverage_map" in cell.tries[0].error


def test_provider_errors_are_recorded_and_the_next_method_is_tried() -> None:
    class BadRequest(Exception):
        status_code = 400

    model = MethodModel({
        "json_schema": [BadRequest("Thinking mode does not support this tool_choice")],
        "function_calling": [BadRequest("nope")],
        "json_mode": [ok(PROBE_SPEC), ok(PROBE_SPEC)],
    })
    cell = probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["spec"])
    assert cell.method == "json_mode"
    assert "tool_choice" in cell.tries[0].error
    assert cell.tries[0].input_tokens == 0


def test_json_mode_gets_the_schema_in_the_system_message() -> None:
    model = MethodModel({"json_schema": [bad()], "function_calling": [bad()],
                         "json_mode": [ok(PROBE_SPEC), ok(PROBE_SPEC)]})
    probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["spec"])
    sent = {m: msgs for m, msgs in model.calls}
    first = sent["json_mode"][0]
    assert isinstance(first, SystemMessage)
    assert "conforms to this JSON schema" in str(first.content)
    assert '"edge_cases"' in str(first.content)
    assert "Do not repeat the schema itself" in str(first.content)  # gpt-oss-20b echoed it
    assert sum(isinstance(m, SystemMessage) for m in sent["json_mode"]) == 1
    assert "JSON schema" not in str(sent["json_schema"][0].content)


def test_a_model_of_another_role_gets_that_roles_max_tokens() -> None:
    # groq:m1 is a developer model too, so its own developer entry (3000) is used;
    # deepseek:m2 is not a QA model, so it gets the QA chain's largest max_tokens.
    models = {"deepseek:m2": MethodModel({"json_schema": [bad()], "function_calling": [bad()],
                                          "json_mode": [bad()]})}
    factory = make_factory(models)
    probe_cell(factory, "deepseek:m2", schema_cases()["tests"])
    assert {b["max_tokens"] for b in factory.built} == {3500}  # type: ignore[attr-defined]


def test_run_probe_covers_models_and_schemas() -> None:
    answers = {"json_schema": [ok(PROBE_SPEC)] * 4}
    factory = make_factory({"groq:m1": MethodModel(answers)})
    cases = [schema_cases()["spec"]]
    seen: list[str] = []
    cells = run_probe(factory, ["groq:m1"], cases, on_cell=lambda c: seen.append(c.model))
    assert [(c.model, c.schema, c.method) for c in cells] == [("groq:m1", "Spec", "json_schema")]
    assert seen == ["groq:m1"]


def _cell() -> ProbeCell:
    return ProbeCell("groq:m1", "Spec", "function_calling", [
        ProbeTry("groq:m1", "Spec", "json_schema", 1, False, error="bad json"),
        ProbeTry("groq:m1", "Spec", "function_calling", 1, True, 1.5, 100, 50),
        ProbeTry("groq:m1", "Spec", "function_calling", 2, True, 2.5, 100, 50),
    ])


def test_csv_has_one_row_per_try_and_one_header(tmp_path: Path) -> None:
    out = tmp_path / "probe" / "2026-11-29.csv"
    write_csv([_cell()], out)
    write_csv([_cell()], out)
    with out.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 6
    assert rows[0]["method"] == "json_schema" and rows[0]["ok"] == "0"
    assert rows[1]["input_tokens"] == "100" and rows[1]["latency_s"] == "1.50"


def test_table_shows_method_latency_tokens_and_errors() -> None:
    text = format_table([_cell(), ProbeCell("deepseek:m2", "Spec")])
    assert "function_calling" in text and "2.0s" in text and "300" in text
    assert "json_schema: bad json" in text
    assert "NONE" in text


@pytest.mark.parametrize("name", ["spec", "code", "tests"])
def test_probe_prompts_are_the_agents_prompts(name: str) -> None:
    case = schema_cases()[name]
    assert isinstance(case.messages[0], SystemMessage)
    assert len(case.messages) == 2


def test_a_transient_error_leaves_the_cell_open() -> None:
    class Overloaded(Exception):
        status_code = 503

    model = MethodModel({"json_schema": [Overloaded("high demand")] * 3})
    cell = probe_cell(make_factory({"groq:m1": model}), "groq:m1", schema_cases()["spec"])
    assert cell.method is None and cell.unavailable
    assert cell.outcome == "UNAVAILABLE"
    assert model.methods() == ["json_schema"] * 3  # retried, then no other method tried
    assert cell.tries[0].unavailable


def test_with_instructions_keeps_a_single_leading_system_message() -> None:
    from langchain_core.messages import HumanMessage

    from devteam.llm.factory import with_instructions

    as_text = with_instructions("hi", "SCHEMA")
    assert [type(m) for m in as_text] == [SystemMessage, HumanMessage]
    no_system = with_instructions([HumanMessage("hi")], "SCHEMA")
    assert isinstance(no_system[0], SystemMessage) and no_system[0].content == "SCHEMA"
    merged = with_instructions([SystemMessage("rules"), HumanMessage("hi")], "SCHEMA")
    assert len(merged) == 2 and merged[0].content == "rules\n\nSCHEMA"
