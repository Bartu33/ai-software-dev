"""Design tokens of the Streamlit pages (UI_DESIGN.md §4): one place for colors, type,
spacing, radii, motion and icons.

Plain data and functions, no Streamlit import, so the tokens can be tested. Two palettes
(§5.9): LIGHT is the main theme (.streamlit/config.toml), DARK the alternative. The page
asks Streamlit which one is active (`palette_for`) and adds `css(palette)` once; the
graph, badges, step feed, progress row and agent cards read the same palette. One state
has one color and one icon everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

# --- base state colors: the same hue in both palettes (UI_DESIGN.md §4.1, §5.8) ------

PENDING: Final = "#3a3f4b"
RUNNING: Final = "#2f6fde"
DONE: Final = "#1f8a4c"
ERROR: Final = "#c0392b"
AWAITING: Final = "#e0b100"
CONTESTED: Final = "#d9822b"
BRAND: Final = "#4f56d9"  # the logo's blue: interaction only, never a state

STATES: Final = ("pending", "running", "done", "error", "awaiting")


@dataclass(frozen=True)
class StateColor:
    fill: str  # graph node, legend dot
    text: str  # text on the fill
    border: str | None  # node outline; None draws no outline


@dataclass(frozen=True)
class Palette:
    name: str  # "light" | "dark" (Streamlit's theme type)
    bg: str
    sidebar_bg: str
    card: str  # agent cards, legend chips
    surface: str  # metric tiles, inputs, code (Streamlit's secondary background)
    surface_raised: str
    border: str
    text: str
    text_muted: str
    primary: str  # filled buttons, white text on it
    primary_text: str  # the brand as text, link or focus ring
    states: dict[str, StateColor]
    contested: StateColor
    # Streamlit's named colors (badges, st.success / st.info / st.warning / st.error):
    # name -> (base, tinted background, text on that background)
    tints: dict[str, tuple[str, str, str]]
    edge_main: str
    edge_loop: str
    edge_loop_used: str
    edge_exit: str
    label_bg: str  # loop counter labels in the graph
    label_text: str
    shadow: str
    logo: str  # file in app/assets/logo


LIGHT: Final = Palette(
    name="light",
    bg="#f5f6f8",
    sidebar_bg="#ffffff",
    card="#ffffff",
    surface="#f5f6f8",
    surface_raised="#eceef2",
    border="#e4e7ed",
    text="#1b1e27",
    text_muted="#5d6472",
    primary=BRAND,
    primary_text="#4048c9",
    states={
        "pending": StateColor("#eef0f4", "#4a5160", "#c3c8d2"),
        "running": StateColor("#e6efff", "#1c4fb0", RUNNING),
        "done": StateColor("#e5f5ec", "#156b3a", DONE),
        "error": StateColor("#fdeaea", "#a02a1e", ERROR),
        "awaiting": StateColor("#fff4cc", "#7a5c00", AWAITING),
    },
    contested=StateColor("#fff0e0", "#9a5512", CONTESTED),
    tints={
        "blue": (RUNNING, "#e6efff", "#1c4fb0"),
        "green": (DONE, "#e5f5ec", "#156b3a"),
        "red": (ERROR, "#fdeaea", "#a02a1e"),
        "yellow": (AWAITING, "#fff4cc", "#7a5c00"),
        "orange": (CONTESTED, "#fff0e0", "#9a5512"),
        "gray": ("#8a909c", "#eef0f4", "#4a5160"),
        "violet": (BRAND, "#eceeff", "#3a41c0"),
    },
    edge_main="#6b7280",
    edge_loop="#9aa0ac",
    edge_loop_used="#4b5263",
    edge_exit="#d3d7df",
    label_bg="#ffffff",
    label_text="#1b1e27",
    shadow="0 1px 2px rgba(16, 24, 40, 0.05), 0 2px 6px rgba(16, 24, 40, 0.06)",
    logo="logo_blue.png",
)

# The original dark look, kept as the alternative theme (values of the first UI).
DARK: Final = Palette(
    name="dark",
    bg="#14161c",
    sidebar_bg="#1e2129",
    card="#1e2129",
    surface="#1e2129",
    surface_raised="#262a34",
    border="#2e323c",
    text="#e6e7eb",
    text_muted="#9aa0ac",
    primary=BRAND,
    primary_text="#9da2ff",
    states={
        "pending": StateColor(PENDING, "#c9ccd3", None),
        "running": StateColor(RUNNING, "#ffffff", None),
        "done": StateColor(DONE, "#ffffff", None),
        "error": StateColor(ERROR, "#ffffff", None),
        "awaiting": StateColor(AWAITING, "#1b1b1b", None),
    },
    contested=StateColor(CONTESTED, "#1b1b1b", None),
    tints={
        "blue": (RUNNING, "#1a2a4a", "#a9c4ff"),
        "green": (DONE, "#15301f", "#8fdcaa"),
        "red": (ERROR, "#3a1a17", "#ffaaa0"),
        "yellow": (AWAITING, "#352c0c", "#f2d36b"),
        "orange": (CONTESTED, "#38250f", "#f5b77a"),
        "gray": ("#5a6070", "#262a34", "#c9ccd3"),
        "violet": (BRAND, "#22244a", "#b4b8ff"),
    },
    edge_main="#b9bdc8",
    edge_loop="#7a8091",
    edge_loop_used="#d6d8de",
    edge_exit="#454a56",
    label_bg="#1e2129",
    label_text="#ffffff",
    shadow="none",
    logo="logo_white.png",
)

PALETTES: Final = {"light": LIGHT, "dark": DARK}
DEFAULT: Final = LIGHT


def palette_for(theme_base: str | None) -> Palette:
    """The palette of the configured Streamlit theme (`st.get_option("theme.base")`); the
    main theme when none is set.

    Not `st.context.theme.type`: that follows the browser's dark mode even though only
    the light theme is configured, and would draw dark cards on the light page."""
    return PALETTES.get(theme_base or "", DEFAULT)


# Main-theme values other modules read directly.
STATE_COLORS: Final[dict[str, tuple[str, str]]] = {
    s: (c.fill, c.text) for s, c in DEFAULT.states.items()}
TINTS: Final = DEFAULT.tints

# Run badge -> Streamlit badge color name (st.badge only takes names).
BADGE_COLORS: Final[dict[str, str]] = {
    "running": "blue",
    "waiting for approval": "yellow",
    "passed": "green",
    "failed": "red",
    "contested": "orange",
    "paused": "gray",
}

# --- icons ---------------------------------------------------------------------------

# Step feed (expander icons): Streamlit material icons.
STEP_ICONS: Final[dict[str, str]] = {
    "done": ":material/check_circle:",
    "failed": ":material/cancel:",
    "info": ":material/info:",
}
# Agent cards, progress row and legend: plain characters next to a word, never alone.
STATE_ICONS: Final[dict[str, str]] = {
    "pending": "○",
    "running": "●",
    "done": "✓",
    "error": "✗",
    "awaiting": "!",
}
# Verification stage row: plain characters, they sit inside markdown text.
STAGE_ICONS: Final[dict[str, str]] = {"passed": "✓", "failed": "✗", "not_run": "·"}

# --- type, spacing, shape, motion ----------------------------------------------------

FONT_SIZES: Final = {"xs": "0.75rem", "sm": "0.85rem", "md": "1rem", "lg": "1.25rem",
                     "xl": "1.6rem", "2xl": "2rem"}
LEADING: Final = {"tight": "1.2", "normal": "1.5"}
SPACE: Final = ("0.25rem", "0.5rem", "0.75rem", "1rem", "1.5rem", "2rem")  # --dt-space-1..6
RADIUS: Final = {"sm": "6px", "md": "10px", "lg": "14px", "full": "999px"}
MOTION: Final = {"fast": "120ms", "base": "200ms"}
AVATAR: Final = {"lg": "52px", "ring": "3px"}

# Column ratios of the page (UI_DESIGN.md §5.3).
MAIN_SPLIT: Final = (1, 2)
METRIC_ROW: Final = (1, 1, 1, 3)
RESULT_ROW: Final = (1, 1, 1, 1, 2)


def variables(palette: Palette = DEFAULT) -> dict[str, str]:
    """CSS custom properties, `--dt-` prefixed."""
    p = palette
    names = {
        "bg": p.bg, "card": p.card, "surface": p.surface,
        "surface-raised": p.surface_raised, "border": p.border, "text": p.text,
        "text-muted": p.text_muted, "primary": p.primary, "primary-text": p.primary_text,
        "shadow": p.shadow,
        "state-running": RUNNING, "state-done": DONE, "state-error": ERROR,
        "state-awaiting": AWAITING, "state-contested": CONTESTED,
    }
    for state, color in p.states.items():
        names[f"state-{state}-fill"] = color.fill
        names[f"state-{state}-on"] = color.text
        names[f"state-{state}-ring"] = color.border or color.fill
    names |= {f"tint-{k}-base": base for k, (base, _, _) in p.tints.items()}
    names |= {f"tint-{k}-bg": bg for k, (_, bg, _) in p.tints.items()}
    names |= {f"tint-{k}-text": text for k, (_, _, text) in p.tints.items()}
    names |= {f"font-size-{k}": v for k, v in FONT_SIZES.items()}
    names |= {f"leading-{k}": v for k, v in LEADING.items()}
    names |= {f"space-{i}": v for i, v in enumerate(SPACE, start=1)}
    names |= {f"radius-{k}": v for k, v in RADIUS.items()}
    names |= {f"motion-{k}": v for k, v in MOTION.items()}
    names |= {f"avatar-{k}": v for k, v in AVATAR.items()}
    return {f"--dt-{k}": v for k, v in names.items()}


# Rules of our own `dt-` classes, and of containers we gave a key (Streamlit adds the
# class `st-key-<key>` for styling). Of Streamlit's internals only the page width, the
# ARIA role of tabs, the graph's container and the welcome note's alert are styled
# (UI_DESIGN.md §3).
RULES: Final = """
[data-testid="stMainBlockContainer"] { max-width: 1500px; padding-top: 2rem; }
/* keyboard focus ring on clickable things; inputs keep Streamlit's own focus border */
a:focus-visible, button:focus-visible, summary:focus-visible, [role="tab"]:focus-visible {
  outline: 2px solid var(--dt-primary-text); outline-offset: 2px; }
[role="tab"][aria-selected="true"] p { color: var(--dt-primary-text); font-weight: 600; }

/* cards: bordered containers keyed dt_card_* are white on the gray page */
[class*="st-key-dt_card"] { background: var(--dt-card); box-shadow: var(--dt-shadow); }

/* welcome card (§5.18): centered, the sidebar hint reads as plain text */
.dt-welcome-head, .dt-welcome-team, .dt-welcome-try { text-align: center; }
.dt-welcome-logo { width: 56px; height: 56px; margin: var(--dt-space-3) auto var(--dt-space-3);
  display: block; }
.dt-welcome-title { font-size: var(--dt-font-size-lg); font-weight: 700;
  line-height: var(--dt-leading-tight); }
.st-key-dt_welcome_note [data-testid="stAlertContainer"] { background: transparent;
  padding: 0; color: var(--dt-text-muted); text-align: center; }
.st-key-dt_welcome_note [data-testid="stAlertContainer"] p { font-size: var(--dt-font-size-sm); }
.dt-welcome-team { display: flex; flex-wrap: wrap; justify-content: center;
  gap: var(--dt-space-3) var(--dt-space-5); margin: var(--dt-space-2) 0; }
.dt-welcome-member { width: 6.5rem; font-size: var(--dt-font-size-xs);
  color: var(--dt-text-muted); line-height: var(--dt-leading-normal); }
.dt-welcome-member img, .dt-welcome-member .dt-avatar-initial { width: 64px; height: 64px;
  border-radius: var(--dt-radius-full); background: var(--dt-surface-raised);
  display: flex; align-items: center; justify-content: center; margin: 0 auto 0.35rem;
  object-fit: cover; }
.dt-welcome-try { font-size: var(--dt-font-size-xs); color: var(--dt-text-muted);
  margin-top: var(--dt-space-2); }
.st-key-dt_examples { margin-bottom: var(--dt-space-3); }
.st-key-dt_examples button { border-radius: var(--dt-radius-full); }

/* page header and section headings (§5.2) */
.dt-page-title { font-size: var(--dt-font-size-2xl); font-weight: 700;
  line-height: var(--dt-leading-tight); letter-spacing: -0.01em; margin: 0; }
.dt-page-sub { color: var(--dt-text-muted); font-size: var(--dt-font-size-sm);
  margin: var(--dt-space-1) 0 var(--dt-space-2); }
.dt-h { font-size: var(--dt-font-size-lg); font-weight: 600;
  line-height: var(--dt-leading-tight); margin: var(--dt-space-2) 0 var(--dt-space-1); }
.dt-h4 { font-size: var(--dt-font-size-md); font-weight: 600; margin: var(--dt-space-2) 0 0; }
.dt-hint { font-size: var(--dt-font-size-sm); color: var(--dt-text-muted);
  margin-top: var(--dt-space-1); }

/* summary card: metric tiles, agent cards, progress row */
.dt-strip { display: flex; flex-wrap: wrap; gap: var(--dt-space-3) var(--dt-space-6);
  align-items: flex-start; }
.dt-top { display: flex; flex-wrap: wrap; gap: var(--dt-space-4); align-items: stretch; }
.dt-metrics { display: flex; flex-wrap: wrap; gap: var(--dt-space-2); }
.dt-metric { background: var(--dt-surface); border: 1px solid var(--dt-border);
  border-radius: var(--dt-radius-md); padding: var(--dt-space-2) var(--dt-space-3);
  min-width: 96px; display: flex; flex-direction: column; justify-content: center; }
.dt-label, .dt-note { font-size: var(--dt-font-size-xs); color: var(--dt-text-muted);
  letter-spacing: 0.06em; text-transform: uppercase; font-weight: 600; }
.dt-note { text-transform: none; letter-spacing: 0; font-weight: 400; }
.dt-value { font-size: var(--dt-font-size-xl); line-height: var(--dt-leading-tight);
  white-space: nowrap; font-variant-numeric: tabular-nums; font-weight: 600; }
.dt-models { font-size: 0.9rem; line-height: var(--dt-leading-normal);
  overflow-wrap: anywhere; }
.dt-role { color: var(--dt-text-muted); }

.dt-team { display: flex; flex-wrap: wrap; gap: var(--dt-space-2); flex: 1 1 560px; }
.dt-agent { --ring: var(--dt-state-pending-ring); --tone: var(--dt-state-pending-on);
  --tone-bg: var(--dt-state-pending-fill);
  flex: 1 1 180px; min-width: 180px; min-height: 84px; display: flex;
  gap: var(--dt-space-3); align-items: center;
  padding: var(--dt-space-2) var(--dt-space-3); background: var(--dt-card);
  border: 1px solid var(--dt-border); border-radius: var(--dt-radius-lg);
  box-shadow: var(--dt-shadow); transition: border-color var(--dt-motion-base) ease; }
.dt-avatar { flex: none; width: var(--dt-avatar-lg); height: var(--dt-avatar-lg);
  border-radius: var(--dt-radius-full); border: var(--dt-avatar-ring) solid var(--ring);
  background: var(--dt-surface-raised); overflow: hidden; display: flex;
  align-items: center; justify-content: center;
  transition: border-color var(--dt-motion-base) ease; }
.dt-avatar img { width: 100%; height: 100%; object-fit: cover; display: block; }
.dt-avatar-initial { font-weight: 600; color: var(--dt-text-muted); }
.dt-agent-body { min-width: 0; line-height: var(--dt-leading-tight); }
.dt-agent-name { font-weight: 600; }
.dt-agent-job { font-size: var(--dt-font-size-xs); color: var(--dt-text-muted);
  margin-top: 0.1rem; }
.dt-agent-status { display: inline-flex; align-items: center; gap: 0.3rem;
  font-size: var(--dt-font-size-xs); font-weight: 600; margin: 0.3rem 0 0.2rem;
  padding: 0.1rem 0.55rem; border-radius: var(--dt-radius-full);
  color: var(--tone); background: var(--tone-bg); }
.dt-agent .dt-models { font-size: var(--dt-font-size-xs); color: var(--dt-text-muted);
  line-height: var(--dt-leading-tight); }
.dt-agent--pending .dt-avatar img { opacity: 0.55; }
.dt-agent--running { --ring: var(--dt-state-running); --tone: var(--dt-tint-blue-text);
  --tone-bg: var(--dt-tint-blue-bg); border-color: var(--dt-state-running); }
.dt-agent--done { --ring: var(--dt-state-done); --tone: var(--dt-tint-green-text);
  --tone-bg: var(--dt-tint-green-bg); }
.dt-agent--error { --ring: var(--dt-state-error); --tone: var(--dt-tint-red-text);
  --tone-bg: var(--dt-tint-red-bg); border-color: var(--dt-state-error); }
.dt-agent--awaiting { --ring: var(--dt-state-awaiting); --tone: var(--dt-tint-yellow-text);
  --tone-bg: var(--dt-tint-yellow-bg); border-color: var(--dt-state-awaiting); }

.dt-progress { list-style: none; display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--dt-space-1) 0; margin: var(--dt-space-3) 0 0; padding: 0;
  font-size: var(--dt-font-size-sm); }
.dt-step { display: flex; align-items: center; gap: 0.35rem; margin: 0;
  color: var(--dt-text-muted); }
.dt-step + .dt-step::before { content: ""; width: 1.6rem; height: 2px;
  margin: 0 var(--dt-space-2); background: var(--dt-border); border-radius: 2px; }
.dt-step-icon { width: 1.2rem; height: 1.2rem; border-radius: var(--dt-radius-full);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 0.7rem; font-weight: 700; background: var(--dt-surface-raised); }
.dt-step-note { color: var(--dt-text-muted); font-size: var(--dt-font-size-xs);
  font-weight: 400; }
.dt-step--done { color: var(--dt-tint-green-text); }
.dt-step--done .dt-step-icon { background: var(--dt-tint-green-bg); }
.dt-step--done + .dt-step::before { background: var(--dt-state-done); }
.dt-step--running { color: var(--dt-tint-blue-text); font-weight: 600; }
.dt-step--running .dt-step-icon { background: var(--dt-tint-blue-bg); }
.dt-step--awaiting { color: var(--dt-tint-yellow-text); font-weight: 600; }
.dt-step--awaiting .dt-step-icon { background: var(--dt-tint-yellow-bg); }
.dt-step--error { color: var(--dt-tint-red-text); font-weight: 600; }
.dt-step--error .dt-step-icon { background: var(--dt-tint-red-bg); }

/* graph card: title on the left, legend chips on the right (§12.3) */
.dt-card-head { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: var(--dt-space-2) var(--dt-space-4); }
@media (min-width: 1200px) { [data-testid="stGraphVizChart"] { min-height: 190px; } }
.dt-legend { display: flex; flex-wrap: wrap; gap: var(--dt-space-1) var(--dt-space-2);
  font-size: var(--dt-font-size-xs); color: var(--dt-text-muted); }
.dt-legend-item { display: inline-flex; align-items: center; gap: 0.35rem;
  padding: 0.15rem 0.55rem; border: 1px solid var(--dt-border);
  border-radius: var(--dt-radius-full); background: var(--dt-card); }
.dt-legend-dot { width: 0.9rem; height: 0.9rem; border-radius: var(--dt-radius-full);
  display: inline-flex; align-items: center; justify-content: center; font-size: 0.55rem;
  font-weight: 700; }
.dt-legend-dot--pending { background: var(--dt-state-pending-fill);
  color: var(--dt-state-pending-on);
  box-shadow: inset 0 0 0 1px var(--dt-state-pending-ring); }
.dt-legend-dot--running { background: var(--dt-state-running-fill);
  color: var(--dt-state-running-on);
  box-shadow: inset 0 0 0 1px var(--dt-state-running-ring); }
.dt-legend-dot--done { background: var(--dt-state-done-fill);
  color: var(--dt-state-done-on);
  box-shadow: inset 0 0 0 1px var(--dt-state-done-ring); }
.dt-legend-dot--error { background: var(--dt-state-error-fill);
  color: var(--dt-state-error-on);
  box-shadow: inset 0 0 0 1px var(--dt-state-error-ring); }
.dt-legend-dot--awaiting { background: var(--dt-state-awaiting-fill);
  color: var(--dt-state-awaiting-on);
  box-shadow: inset 0 0 0 1px var(--dt-state-awaiting-ring); }
.dt-legend-dash { width: 1.2rem; border-top: 1.5px dashed var(--dt-text-muted); }

.dt-sr { position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip: rect(0 0 0 0); white-space: nowrap; }

/* motion (§5.16): short, CSS only, off for prefers-reduced-motion */
@keyframes dt-breathe {
  0%, 100% { box-shadow: 0 0 0 0 rgba(47, 111, 222, 0.45); }
  50% { box-shadow: 0 0 0 5px rgba(47, 111, 222, 0); }
}
@keyframes dt-blink { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }
.dt-agent--running .dt-avatar { animation: dt-breathe 1.6s ease-in-out infinite; }
.dt-step--running .dt-step-icon { animation: dt-blink 1.6s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) {
  .dt-agent, .dt-avatar, .dt-step-icon { animation: none !important;
    transition: none !important; }
}

/* narrow screens (§5.4): smaller cards, the graph scrolls sideways instead of shrinking */
@media (max-width: 1199px) {
  .dt-team { flex-basis: 100%; }
  .dt-agent { flex-basis: 120px; min-width: 120px; flex-direction: column;
    text-align: center; gap: var(--dt-space-1); padding: var(--dt-space-2);
    --dt-avatar-lg: 44px; }
}
@media (max-width: 767px) {
  .dt-page-title { font-size: var(--dt-font-size-xl); }
  .dt-metric { min-width: 0; flex: 1 1 0; }
  .dt-agent { --dt-avatar-lg: 40px; min-height: 58px; flex-basis: 100%;
    flex-direction: row; text-align: left; gap: var(--dt-space-3); }
  .dt-progress { gap: var(--dt-space-2) var(--dt-space-4); }
  .dt-step + .dt-step::before { display: none; }
  [data-testid="stGraphVizChart"] { overflow-x: auto; }
  [data-testid="stGraphVizChart"] svg { min-width: 720px; }
}
"""


def config_toml(palette: Palette = DEFAULT) -> str:
    """`.streamlit/config.toml` for a palette; a test keeps the file in sync with the
    main one. Only one theme is configured, so the page opens in it whatever the
    browser prefers; `config_toml(DARK)` gives the alternative."""
    p = palette
    lines = [
        "# Theme of the page in app/main.py; read when streamlit is started from the project",
        "# folder. Generated by devteam.ui.theme.config_toml() (tests/test_ui_theme.py",
        "# checks it); config_toml(theme.DARK) gives the dark alternative.",
        "[theme]",
        f'base = "{p.name}"',
        f'primaryColor = "{p.primary}"',
        f'backgroundColor = "{p.bg}"',
        f'secondaryBackgroundColor = "{p.surface}"',
        f'textColor = "{p.text}"',
        f'linkColor = "{p.primary_text}"',
        f'borderColor = "{p.border}"',
        f'baseRadius = "{RADIUS["md"]}"',
        f'buttonRadius = "{RADIUS["md"]}"',
        "showSidebarBorder = true",
    ]
    for name, (base, background, text) in p.tints.items():
        lines += [f'{name}Color = "{base}"', f'{name}BackgroundColor = "{background}"',
                  f'{name}TextColor = "{text}"']
    lines += ["", "[theme.sidebar]", f'backgroundColor = "{p.sidebar_bg}"',
              f'secondaryBackgroundColor = "{p.surface}"',
              "", "[client]", 'toolbarMode = "minimal"']
    return "\n".join(lines) + "\n"


def contrast(foreground: str, background: str) -> float:
    """WCAG contrast ratio of two #rrggbb colors (1 to 21)."""

    def luminance(color: str) -> float:
        rgb = [int(color.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    hi, lo = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def css(palette: Palette = DEFAULT) -> str:
    """The page's <style> block: token variables, then the rules."""
    props = "\n".join(f"  {k}: {v};" for k, v in variables(palette).items())
    return f"<style>\n:root {{\n{props}\n}}\n{RULES.strip()}\n</style>"
