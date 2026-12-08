"""Pictures next to the steps of the feed (UI_DESIGN.md §6.2, §6.4)."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from devteam.ui import avatars, panels

APP = Path(__file__).resolve().parents[1] / "app"
AVATARS = APP / "assets" / "avatars"
LOGO = APP / "assets" / "logo" / "logo_blue.png"


def test_agents_get_their_avatar_the_rest_the_logo() -> None:
    groups = {key for key, _ in panels.GROUPS.values()}
    for group in groups:
        path = avatars.picture_for(group, AVATARS, LOGO)
        assert path.is_file(), group
        expected = AVATARS / f"{group}.png" if group in avatars.AGENT_GROUPS else LOGO
        assert path == expected
    assert {"sandbox", "finalize"} <= groups - set(avatars.AGENT_GROUPS)


def test_step_png_is_round_with_a_neutral_ring() -> None:
    data = avatars.step_png(AVATARS / "qa.png")
    assert data is not None
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    assert image.size == (64, 64)
    assert image.getpixel((0, 0))[3] == 0  # corners cut away
    assert image.getpixel((32, 32))[3] == 255
    ring = "#{:02x}{:02x}{:02x}".format(*image.getpixel((32, 1))[:3])
    assert ring == avatars.NEUTRAL_RING


def test_missing_picture_gives_none(tmp_path: Path) -> None:
    assert avatars.step_png(tmp_path / "nope.png") is None
    broken = tmp_path / "broken.png"
    broken.write_text("not a png", encoding="utf-8")
    assert avatars.step_png(broken) is None
