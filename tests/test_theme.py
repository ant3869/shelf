"""The Nexco Dark port: token values match the kit, readable text meets contrast, and the style sheet is built from tokens."""
from __future__ import annotations

from shelf_app import theme
from shelf_app.readers import tiles
from shelf_app.ui import style


def test_tokens_match_the_kit() -> None:
    d = theme.DARK
    assert (d.base, d.surface, d.card, d.card_hover) == ("#0b0b0d", "#0f0f12", "#141417", "#1a1a1e")
    assert (d.green, d.amber, d.red, d.blue, d.purple, d.teal) == (
        "#4ade80", "#fbbf24", "#f87171", "#60a5fa", "#a78bfa", "#2dd4bf")
    assert (theme.RADIUS, theme.RADIUS_LG, theme.RADIUS_XL) == (6, 8, 12)


def test_readable_text_meets_contrast_on_every_surface() -> None:
    p = theme.DARK  # the light palette is ported but not shipped, so it is not checked here
    for surface in (p.base, p.surface, p.card, p.card_hover):
        assert theme.contrast(p.text, surface) >= 7
        assert theme.contrast(p.text_secondary, surface) >= 4.5, surface
        assert theme.contrast(p.blue, surface) >= 4.5
        assert theme.contrast(p.amber, surface) >= 4.5


def test_mix_is_a_srgb_blend() -> None:
    assert theme.mix("#ffffff", "#000000", 50) == "#808080"
    assert theme.mix("#123456", "#abcdef", 100) == "#123456"
    assert theme.mix("#123456", "#abcdef", 0) == "#abcdef"


def test_stylesheet_uses_tokens_and_no_effects(qapp) -> None:
    sheet = style.stylesheet(theme.DARK, "Segoe UI", "Consolas")
    assert theme.DARK.card in sheet and theme.DARK.blue in sheet and '"Segoe UI"' in sheet
    for forbidden in ("gradient", "box-shadow", "blur"):
        assert forbidden not in sheet
    assert "font-weight: 700" not in sheet and "bold" not in sheet  # semibold is the heaviest weight


def test_fonts_fall_back_to_an_installed_family(qapp) -> None:
    sans, mono = style.fonts()
    assert sans and mono


def test_tiles_use_the_dark_surface_tokens() -> None:
    assert tiles.PANEL == theme.rgb(theme.DARK.card)
    assert tiles.ACCENT == theme.rgb(theme.DARK.blue)
