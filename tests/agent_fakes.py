"""Fake chat models for the agent tests: the real `ModelFactory` runs, no request leaves.

Every role gets its own fake model. A model plays its script in order (a structured
answer, a raw text answer, or an exception) and records every input it was sent.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, SecretStr

from devteam.agents.analyst import Analyst
from devteam.agents.developer import Developer
from devteam.agents.qa import QA
from devteam.llm.factory import ModelFactory
from devteam.llm.runs import RunRegistry
from devteam.settings import ApiKeys, Settings

MODELS = {
    "analyst": "groq:analyst-model",
    "developer": "deepseek:dev-model",
    "qa": "nvidia:qa-model",
}


def raw(text: str = "", tokens: tuple[int, int] = (100, 50)) -> AIMessage:
    return AIMessage(
        content=text,
        usage_metadata={"input_tokens": tokens[0], "output_tokens": tokens[1],
                        "total_tokens": sum(tokens)},
    )


def ok(value: BaseModel, tokens: tuple[int, int] = (100, 50)) -> dict[str, Any]:
    return {"raw": raw(value.model_dump_json(), tokens), "parsed": value, "parsing_error": None}


def bad(text: str = "{not json", error: str = "Invalid JSON: EOF while parsing",
        tokens: tuple[int, int] = (100, 50)) -> dict[str, Any]:
    return {"raw": raw(text, tokens), "parsed": None, "parsing_error": ValueError(error)}


class FakeModel:
    def __init__(self, script: list[Any] | None = None) -> None:
        self.script = list(script or [])
        self.inputs: list[list[BaseMessage]] = []
        self.schema: Any = None
        self.build_kwargs: list[dict[str, Any]] = []

    def invoke(self, input: Any) -> Any:
        self.inputs.append(list(input))
        if not self.script:
            raise AssertionError("FakeModel: no scripted answer left")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def with_structured_output(self, schema: Any, **kwargs: Any) -> FakeModel:
        self.schema = schema
        return self

    def texts(self) -> list[str]:
        """Every message content this model was sent."""
        return [str(m.content) for call in self.inputs for m in call]


class FakeInit:
    def __init__(self, models: dict[str, FakeModel]) -> None:
        self.models = models

    def __call__(self, model: str, **kwargs: Any) -> FakeModel:
        key = model if ":" in model else f"nvidia:{model}"  # NVIDIA is built by bare id
        fake = self.models.setdefault(key, FakeModel())
        fake.build_kwargs.append(kwargs)
        return fake


def agent_settings(**workflow: Any) -> Settings:
    def entry(key: str, family: str, **extra: Any) -> dict[str, Any]:
        provider, model = key.split(":", 1)
        return {"provider": provider, "model": model, "family": family, "max_tokens": 500,
                "temperature": 0.2, **extra}

    return Settings.model_validate(
        {
            "models": {
                "analyst": [entry(MODELS["analyst"], "a-family")],
                "developer": [entry(MODELS["developer"], "d-family", fix_temperature=0.4)],
                "qa": [entry(MODELS["qa"], "q-family")],
            },
            "workflow": workflow,
        }
    )


def api_keys() -> ApiKeys:
    return ApiKeys(
        _env_file=None,
        groq_api_key=SecretStr("test-groq-key"),
        deepseek_api_key=SecretStr("test-deepseek-key"),
        nvidia_api_key=SecretStr("test-nvidia-key"),
    )


class Team:
    """The three real agents on fake models, sharing one factory and run registry."""

    def __init__(self, settings: Settings | None = None, **scripts: list[Any]) -> None:
        self.settings = settings or agent_settings()
        self.models = {MODELS[role]: FakeModel(scripts.get(role)) for role in MODELS}
        self.factory = ModelFactory(self.settings, api_keys(), init=FakeInit(self.models),
                                    sleep=lambda _: None)
        self.runs = RunRegistry(self.settings)
        self.analyst = Analyst(self.factory, self.runs)
        self.developer = Developer(self.factory, self.runs)
        self.qa = QA(self.factory, self.runs)

    def model(self, role: str) -> FakeModel:
        return self.models[MODELS[role]]
