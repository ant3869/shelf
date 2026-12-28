"""Nexco Dark design tokens, ported to Python (source: ant3869/Nexco-Dark tokens/colors.css, spacing.css, typography.css).

The kit is CSS and React; this app is Qt. Following the kit's guidance for a host app, the tokens are mapped rather than the
stylesheet loaded: values below are the exported ones, and `ui/style.py` turns them into Qt styling. Pure Python, no Qt, so the
reader worker can use the same colours for the tiles it draws.

Rules carried over from the spec: depth comes from the surface steps (base, surface, card, card-hover) and 1px borders, never
shadows, blur or gradients; accents carry meaning only (green live, amber warning, red critical, blue info/selection, purple AI,
teal memory); the heaviest weight is semibold; radii are 6, 8 and 12 px.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    name: str
    base: str  # page
    surface: str  # shell and panels
    card: str
    card_hover: str  # raised, active or selected
    border: str
    border_subtle: str
    scrollbar: str
    scrollbar_hover: str
    text: str
    text_secondary: str
    text_muted: str  # placeholders and section labels only: below 4.5:1 on cards
    green: str
    amber: str
    red: str
    blue: str
    purple: str
    teal: str
    blue_500: str  # fills for the primary button and selection


DARK = Palette(
    name="dark", base="#0b0b0d", surface="#0f0f12", card="#141417", card_hover="#1a1a1e",
    border="#1e1e24", border_subtle="#17171c", scrollbar="#2a2a32", scrollbar_hover="#3a3a46",
    # The kit's secondary text is #7a7a8a, 4.36:1 on cards (below AA). Lightened to pass 4.5:1 on every surface, because
    # this app shows file names, sizes and paths in it. Muted is unchanged and is only used for section labels.
    text="#e4e4e8", text_secondary="#868696", text_muted="#4a4a58",
    green="#4ade80", amber="#fbbf24", red="#f87171", blue="#60a5fa", purple="#a78bfa", teal="#2dd4bf", blue_500="#3b82f6",
)

LIGHT = Palette(
    name="light", base="#f4f4f6", surface="#fafafb", card="#ffffff", card_hover="#f0f0f3",
    border="#e2e2e8", border_subtle="#ebebef", scrollbar="#d4d4dc", scrollbar_hover="#b8b8c4",
    text="#18181b", text_secondary="#5a5a66", text_muted="#8a8a96",
    green="#15803d", amber="#b45309", red="#dc2626", blue="#2563eb", purple="#7c3aed", teal="#0f766e", blue_500="#3b82f6",
)

PALETTES = {"dark": DARK, "light": LIGHT}

# Radii (px): small inner details, controls, inputs and panels, cards.
RADIUS_SM, RADIUS, RADIUS_LG, RADIUS_XL = 4, 6, 8, 12
# Type sizes (px): section labels, badges, buttons and secondary text, body, page title.
TEXT_XXS, TEXT_BADGE, TEXT_XS, TEXT_SM, TEXT_LG = 10, 11, 12, 14, 18
# The families the kit specifies, then the fallbacks it documents. Fonts are not bundled (their licences were not
# verified); drop Outfit and JetBrains Mono .ttf files into shelf_app/assets/fonts and they are picked up.
SANS_STACK = ("Outfit", "Segoe UI Variable Text", "Segoe UI", "Arial")
MONO_STACK = ("JetBrains Mono", "Cascadia Mono", "Consolas", "Courier New")


def rgb(colour: str) -> tuple[int, int, int]:
    value = colour.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def mix(foreground: str, background: str, percent: int) -> str:
    """`color-mix(in srgb, foreground percent%, background)`: Qt style sheets have no color-mix, so tints are computed."""
    f, b = rgb(foreground), rgb(background)
    return "#" + "".join(f"{round(fc * percent / 100 + bc * (100 - percent) / 100):02x}" for fc, bc in zip(f, b))


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two colours."""
    def luminance(colour: str) -> float:
        parts = [c / 255 for c in rgb(colour)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
