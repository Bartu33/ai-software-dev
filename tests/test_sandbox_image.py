"""The sandbox image is checked against the files it was built from (no Docker needed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from docker.errors import ImageNotFound

from devteam.execution import sandbox
from devteam.execution.sandbox import (
    IMAGE_LABEL,
    SandboxUnavailable,
    ensure_image,
    sandbox_fingerprint,
)


class FakeImage:
    def __init__(self, labels: dict[str, str] | None) -> None:
        self.labels = labels


class FakeImages:
    def __init__(self, image: FakeImage | None) -> None:
        self.image = image
        self.built: dict[str, Any] = {}

    def get(self, name: str) -> FakeImage:
        if self.image is None:
            raise ImageNotFound(name)
        return self.image

    def build(self, **kwargs: Any) -> None:
        self.built = kwargs


class FakeClient:
    def __init__(self, image: FakeImage | None) -> None:
        self.images = FakeImages(image)


def test_up_to_date_image_is_accepted() -> None:
    ensure_image(FakeClient(FakeImage({IMAGE_LABEL: sandbox_fingerprint()})), "img:2")


def test_missing_image() -> None:
    with pytest.raises(SandboxUnavailable, match="not found"):
        ensure_image(FakeClient(None), "img:2")


@pytest.mark.parametrize("labels", [None, {}, {IMAGE_LABEL: "0123456789abcdef"}])
def test_old_or_unlabeled_image_must_be_rebuilt(labels: dict[str, str] | None) -> None:
    with pytest.raises(SandboxUnavailable, match="out of date"):
        ensure_image(FakeClient(FakeImage(labels)), "img:2")


def test_build_stores_the_fingerprint_as_a_label() -> None:
    client = FakeClient(None)
    sandbox.build_image("img:2", client=client)
    assert client.images.built["tag"] == "img:2"
    assert client.images.built["labels"] == {IMAGE_LABEL: sandbox_fingerprint()}


def test_fingerprint_follows_the_runner_and_ignores_line_endings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dockerfile, runner = tmp_path / "Dockerfile", tmp_path / "runner.py"
    dockerfile.write_bytes(b"FROM python\n")
    runner.write_bytes(b"print(1)\n")
    monkeypatch.setattr(sandbox, "DOCKERFILE_PATH", dockerfile)
    monkeypatch.setattr(sandbox, "RUNNER_PATH", runner)
    original = sandbox_fingerprint()

    runner.write_bytes(b"print(1)\r\n")  # Windows checkout
    assert sandbox_fingerprint() == original
    runner.write_bytes(b"print(2)\n")  # a real change
    assert sandbox_fingerprint() != original
