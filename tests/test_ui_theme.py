"""Design tokens (UI_DESIGN.md §4, §5.9, §5.15): contrast in both palettes, one color and
icon per state, the main (light) theme in .streamlit/config.toml, and the dark palette
drawing the original graph."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import get_args

import pytest

from devteam.graph import build_graph
from devteam.settings import Settings
from devteam.ui import graph_view, layout, theme
from tests.test_ui import fake_deps

CONFIG = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"
AA_TEXT = 4.5
AA_LARGE = 3.0
PALETTES = [theme.LIGHT, theme.DARK]


def test_contrast_formula() -> None:
    assert theme.contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert theme.contrast("#777777", "#777777") == pytest.approx(1.0)


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.name)
def test_text_colors_pass_aa_on_every_surface(palette: theme.Palette) -> None:
    surfaces = (palette.bg, palette.card, palette.surface, palette.surface_raised,
                palette.sidebar_bg)
    for surface in surfaces:
        for color in (palette.text, palette.text_muted, palette.primary_text):
            assert theme.contrast(color, surface) >= AA_TEXT, (color, surface)


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.name)
def test_white_on_the_brand_fill_passes_aa(palette: theme.Palette) -> None:
    assert theme.contrast("#ffffff", palette.primary) >= AA_TEXT


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.name)
def test_state_text_is_readable_on_its_fill(palette: theme.Palette) -> None:
    assert set(palette.states) == set(get_args(graph_view.NodeState))
    for color in (*palette.states.values(), palette.contested):
        # graph labels are 10 pt; light fills are pale, so they reach full AA
        minimum = AA_TEXT if palette is theme.LIGHT else AA_LARGE
        assert theme.contrast(color.text, color.fill) >= minimum, color


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.name)
def test_alert_and_badge_text_is_readable(palette: theme.Palette) -> None:
    for name, (_, background, text) in palette.tints.items():
        assert theme.contrast(text, background) >= AA_TEXT, name


def test_one_state_one_hue_in_both_palettes() -> None:
    """Running is blue, done green ... in the graph, badges, alerts and cards alike."""
    for palette in PALETTES:
        assert palette.tints["blue"][0] == theme.RUNNING
        assert palette.tints["green"][0] == theme.DONE
        assert palette.tints["red"][0] == theme.ERROR
        assert palette.tints["yellow"][0] == theme.AWAITING
        assert palette.tints["orange"][0] == theme.CONTESTED
    for state, base in (("running", theme.RUNNING), ("done", theme.DONE),
                        ("error", theme.ERROR), ("awaiting", theme.AWAITING)):
        assert theme.LIGHT.states[state].border == base  # light: the outline
        assert theme.DARK.states[state].fill == base  # dark: the fill


def test_every_state_has_one_color_and_one_icon() -> None:
    assert set(layout.BADGE_COLORS) == set(theme.BADGE_COLORS)
    assert set(theme.BADGE_COLORS.values()) <= set(theme.TINTS)
    assert set(layout.STEP_ICONS) == set(theme.STEP_ICONS)
    assert set(theme.STATE_ICONS) == set(theme.STATES)
    assert set(theme.STAGE_ICONS) == {"passed", "failed", "not_run"}
    for state in theme.STATES:
        assert graph_view.NODE_COLORS[state] == theme.STATE_COLORS[state]  # graph reads them


def test_brand_is_not_a_state_color() -> None:
    for palette in PALETTES:
        used = {c.fill for c in palette.states.values()}
        used |= {c.border for c in palette.states.values() if c.border}
        assert palette.primary not in used | {theme.CONTESTED}


def test_palette_for_streamlit_theme_type() -> None:
    assert theme.palette_for("light") is theme.LIGHT
    assert theme.palette_for("dark") is theme.DARK
    assert theme.palette_for(None) is theme.DEFAULT is theme.LIGHT  # main theme is light


def test_config_toml_is_the_light_theme() -> None:
    text = CONFIG.read_text(encoding="utf-8")
    assert text == theme.config_toml()
    assert 'base = "light"' in text and "[theme.dark]" not in text  # opens light always
    assert 'base = "dark"' in theme.config_toml(theme.DARK)


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.name)
def test_css_declares_the_tokens(palette: theme.Palette) -> None:
    css = theme.css(palette)
    assert css.startswith("<style>") and css.endswith("</style>")
    for name, value in theme.variables(palette).items():
        assert f"{name}: {value};" in css
    assert "opacity: 0.7" not in css  # muted text has a color of its own (§5.15)


def test_dark_palette_draws_the_original_graph(tmp_path: Path) -> None:
    """The first UI's DOT, byte for byte: only the main theme's colors changed (§12.7)."""
    settings = Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})
    topo = graph_view.topology(build_graph(fake_deps(settings)).get_graph())
    dot = graph_view.to_dot(topo, {"analyst": "done", "spec_review": "awaiting"},
                            Counter({("verify", "developer_fix"): 2}), palette=theme.DARK)
    assert '"analyst" [label="Analyst", fillcolor="#1f8a4c", fontcolor="#ffffff"];' in dot
    assert ('"spec_review" [label="Spec review", fillcolor="#e0b100", '
            'fontcolor="#1b1b1b"];') in dot
    assert '"developer_write" -> "verify" [color="#b9bdc8", penwidth=1.6];' in dot
    assert 'bgcolor="#1e2129"' in dot and "penwidth=1.2" not in dot
    light = graph_view.to_dot(topo, {"analyst": "done"}, Counter())
    assert f'color="{theme.DONE}", penwidth=1.2' in light  # light nodes get an outline


def test_page_follows_config_not_the_browser() -> None:
    """The browser's dark mode must not pick the dark palette while config.toml is light."""
    app = Path(__file__).resolve().parents[1] / "app"
    for page in ("main.py", "run.py"):
        source = (app / page).read_text(encoding="utf-8")
        assert 'st.get_option("theme.base")' in source
        assert "st.context.theme" not in source
    assert theme.palette_for("light") is theme.LIGHT


def test_focus_ring_leaves_inputs_alone() -> None:
    css = theme.css()
    assert "\n:focus-visible" not in css  # a global ring drew a line over the request box
    assert "button:focus-visible" in css
