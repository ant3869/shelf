"""Turn the Nexco Dark tokens into Qt: a palette (so native controls such as check marks follow), fonts and a style sheet."""
from __future__ import annotations

from importlib import resources
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette

from ..theme import (MONO_STACK, RADIUS, RADIUS_LG, RADIUS_SM, RADIUS_XL, SANS_STACK, TEXT_BADGE, TEXT_SM, TEXT_XS,
                     TEXT_XXS, Palette, mix)

ASSETS = Path(__file__).resolve().parent.parent / "assets"
_CHECK = str(ASSETS / "check.svg").replace("\\", "/")


def app_icon() -> QIcon:
    """The Shelf brand icon (multi-size .ico: window, taskbar, tray)."""
    return QIcon(str(ASSETS / "shelf.ico"))


def install_bundled_fonts() -> int:
    """Register any .ttf or .otf the owner placed in shelf_app/assets/fonts. Returns how many loaded."""
    folder = resources.files("shelf_app").joinpath("assets/fonts")
    if not folder.is_dir():
        return 0
    loaded = 0
    for item in folder.iterdir():
        if item.name.lower().endswith((".ttf", ".otf")) and QFontDatabase.addApplicationFont(str(item)) >= 0:
            loaded += 1
    return loaded


def first_installed(stack: tuple[str, ...]) -> str:
    installed = {f.casefold() for f in QFontDatabase.families()}
    return next((name for name in stack if name.casefold() in installed), stack[-1])


def fonts() -> tuple[str, str]:
    """(sans, mono) family names to use: the kit's fonts when installed, else its documented fallbacks."""
    return first_installed(SANS_STACK), first_installed(MONO_STACK)


def qpalette(p: Palette) -> QPalette:
    pal = QPalette()
    role = QPalette.ColorRole
    for name, colour in ((role.Window, p.surface), (role.WindowText, p.text), (role.Base, p.base),
                         (role.AlternateBase, p.card), (role.Text, p.text), (role.Button, p.card),
                         (role.ButtonText, p.text_secondary), (role.ToolTipBase, p.card_hover),
                         (role.ToolTipText, p.text), (role.PlaceholderText, p.text_muted),
                         (role.Highlight, p.blue_500), (role.HighlightedText, "#ffffff"), (role.Link, p.blue)):
        pal.setColor(name, QColor(colour))
    pal.setColor(QPalette.ColorGroup.Disabled, role.ButtonText, QColor(p.text_muted))
    pal.setColor(QPalette.ColorGroup.Disabled, role.Text, QColor(p.text_muted))
    return pal


def section_font(base: QFont) -> QFont:
    """The spec's label-caps: 10px, semibold, wide tracking. Style sheets cannot set tracking, so this is applied in code."""
    font = QFont(base)
    font.setPixelSize(TEXT_XXS)
    font.setWeight(QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
    return font


def stylesheet(p: Palette, sans: str, mono: str) -> str:
    primary = (mix(p.blue_500, p.card, 10), mix(p.blue_500, p.card, 40), mix(p.blue_500, p.card, 20))
    danger = (mix(p.red, p.card, 12), mix(p.red, p.card, 40), mix(p.red, p.card, 22))
    return f"""
QWidget {{ background: {p.surface}; color: {p.text}; font-family: "{sans}"; font-size: {TEXT_SM}px; }}
QMainWindow {{ background: {p.base}; }}
QSplitter::handle {{ background: {p.border}; }}
QLabel {{ background: transparent; }}
QLabel#appTitle {{ font-size: 18px; font-weight: 600; }}
QLabel#heading {{ color: {p.text_muted}; font-size: {TEXT_XXS}px; font-weight: 600; margin-top: 8px; }}
QLabel#muted {{ color: {p.text_secondary}; font-size: {TEXT_XS}px; }}
QLabel#warning {{ color: {p.amber}; font-size: {TEXT_XS}px; }}
QLabel#cover {{ background: {p.base}; border: 1px solid {p.border}; border-radius: {RADIUS_XL}px; }}
QLabel#count {{ color: {p.blue}; background: {mix(p.blue_500, p.surface, 20)}; border-radius: 9px; padding: 1px 8px;
               font-size: {TEXT_BADGE}px; font-weight: 600; }}
QLineEdit, QPlainTextEdit, QComboBox {{ background: {p.base}; border: 1px solid {p.border}; border-radius: {RADIUS_LG}px;
               padding: 5px 8px; selection-background-color: {p.blue_500}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 2px solid {p.blue}; padding: 4px 7px; }}
QLineEdit:read-only {{ color: {p.text_secondary}; }}
QPlainTextEdit#evidence {{ font-family: "{mono}"; font-size: {TEXT_XS}px; background: {p.base}; }}
QComboBox QAbstractItemView {{ background: {p.card}; border: 1px solid {p.border}; selection-background-color: {p.card_hover}; }}
QPushButton {{ background: {p.card}; border: 1px solid {p.border}; border-radius: {RADIUS}px; color: {p.text_secondary};
               padding: 5px 10px; font-size: {TEXT_XS}px; }}
QPushButton:hover {{ background: {p.card_hover}; color: {p.text}; }}
QPushButton:focus {{ border: 2px solid {p.blue}; padding: 4px 9px; }}
QPushButton:disabled {{ color: {p.text_muted}; background: {p.surface}; }}
QPushButton[variant="primary"] {{ background: {primary[0]}; border-color: {primary[1]}; color: {p.blue}; font-weight: 500; }}
QPushButton[variant="primary"]:hover {{ background: {primary[2]}; color: {p.blue}; }}
QPushButton[variant="danger"] {{ background: {danger[0]}; border-color: {danger[1]}; color: {p.red}; font-weight: 500; }}
QPushButton[variant="danger"]:hover {{ background: {danger[2]}; color: {p.red}; }}
QPushButton[variant="danger"]:disabled {{ background: {p.surface}; border-color: {p.border}; color: {p.text_muted}; }}
QListWidget {{ background: {p.base}; border: 1px solid {p.border}; border-radius: {RADIUS_LG}px; padding: 4px; outline: none; }}
QListWidget:focus {{ border: 2px solid {p.blue}; padding: 3px; }}
QListWidget::item {{ padding: 3px 8px; border-radius: {RADIUS_SM}px; }}
QListWidget::item:selected {{ background: {p.card_hover}; color: {p.text}; }}
QListWidget#nav {{ background: transparent; border: none; padding: 0; }}
QListWidget#nav:focus {{ border: none; padding: 0; }}
QListWidget#nav::item {{ padding: 5px 10px; border-radius: {RADIUS}px; color: {p.text_secondary}; font-weight: 500; }}
QListWidget#nav::item:hover {{ background: {p.card}; color: {p.text}; }}
QListWidget#nav::item:selected {{ background: {p.card_hover}; color: {p.text}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {p.scrollbar_hover}; border-radius: {RADIUS_SM}px; background: {p.base}; }}
QCheckBox::indicator:checked {{ background: {p.blue_500} url({_CHECK}); border-color: {p.blue}; }}
QCheckBox::indicator:focus {{ border: 2px solid {p.blue}; }}
QCheckBox:focus {{ color: {p.blue}; }}
QStatusBar {{ background: {p.surface}; color: {p.text_secondary}; border-top: 1px solid {p.border}; font-size: {TEXT_XS}px; }}
QStatusBar::item {{ border: none; }}
QToolTip {{ background: {p.card_hover}; color: {p.text}; border: 1px solid {p.border}; padding: 4px 6px; }}
QDialog {{ background: {p.surface}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {p.scrollbar}; border-radius: 2px; min-height: 24px; margin: 0 2px; }}
QScrollBar::handle:horizontal {{ background: {p.scrollbar}; border-radius: 2px; min-width: 24px; margin: 2px 0; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {p.scrollbar_hover}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QListView#gallery {{ background: {p.base}; }}
""".strip()
