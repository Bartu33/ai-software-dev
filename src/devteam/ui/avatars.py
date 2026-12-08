"""Small round pictures next to the steps of the feed (UI_DESIGN.md §6.2): the agent's
avatar, or the project logo for steps that are not an agent (verification, result).
Drawn with Pillow, so the page shows them with plain `st.image`.

Plain functions: a file in, PNG bytes out. A missing or broken file gives None; the page
then shows the role's initial (§6.4).
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw

from devteam.ui import theme

NEUTRAL_RING: Final = theme.LIGHT.border  # never a state color (§6.4 rule 5)

# Step group (panels.GROUPS) -> picture: agents get their avatar, the rest the logo.
AGENT_GROUPS: Final = ("analyst", "developer", "qa")


def picture_for(group: str, avatars_dir: Path, logo: Path) -> Path:
    return avatars_dir / f"{group}.png" if group in AGENT_GROUPS else logo


def round_png(path: Path, *, size: int = 128, ring: str | None = None, ring_width: int = 8,
              faded: bool = False, backdrop: str = theme.LIGHT.surface_raised) -> bytes | None:
    """The picture cut to a circle on `backdrop`, with an optional ring, as PNG bytes.

    `size` is in pixels of the file; the page draws it smaller for sharp edges.
    """
    try:
        with Image.open(path) as source:
            picture = source.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return None
    if faded:  # waiting agents: half transparent
        picture.putalpha(picture.getchannel("A").point(lambda a: a // 2))
    disc = Image.new("RGBA", (size, size), backdrop)
    disc.alpha_composite(picture)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    result = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    result.paste(disc, (0, 0), mask)
    if ring:
        inset = ring_width // 2
        ImageDraw.Draw(result).ellipse((inset, inset, size - 1 - inset, size - 1 - inset),
                                       outline=ring, width=ring_width)
    buffer = io.BytesIO()
    result.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def step_png(path: Path) -> bytes | None:
    """Small picture next to a step: always the neutral ring, whatever the step's state
    (the step's own icon shows that, §6.4 rule 5)."""
    return round_png(path, size=64, ring=NEUTRAL_RING, ring_width=3,
                     backdrop=theme.LIGHT.card)
