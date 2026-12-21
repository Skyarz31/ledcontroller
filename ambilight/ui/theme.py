"""Thème « Vice » (repris de Terminus) : bleu #395FCE et rose #FF8395, clair ou sombre."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor

FONT_UI = "Segoe UI Variable Text"
FONT_ICONS = "Segoe Fluent Icons"


@dataclass(frozen=True)
class Palette:
    name: str
    dark: bool
    bg: str
    panel: str
    raised: str
    hover: str
    line: str
    line_strong: str
    text: str
    muted: str
    faint: str
    accent: str
    on_accent: str
    danger: str
    warn: str
    ok: str
    thumb: str
    accent2: str


VICE_DAY = Palette(
    "vice-day", False, bg="#F6F8FF", panel="#ECF0FC", raised="#FFFFFF", hover="#E3E9FA",
    line="#DDE3F5", line_strong="#C3CCE8", text="#14193A", muted="#566090", faint="#8791BA",
    accent="#395FCE", on_accent="#FFFFFF", danger="#D92D20", warn="#A66F00", ok="#1F8A4C",
    thumb="#FFFFFF", accent2="#FF8395",
)

VICE_NIGHT = Palette(
    "vice-night", True, bg="#0D1128", panel="#141A3D", raised="#1B2350", hover="#28336B",
    line="#2A3466", line_strong="#44509A", text="#F6F7FF", muted="#A9B2DC", faint="#7882B5",
    accent="#FF8395", on_accent="#2A0A14", danger="#FF5A4F", warn="#FFD60A", ok="#34D399",
    thumb="#5B67B0", accent2="#5B84F0",
)

_current = VICE_NIGHT


def current() -> Palette:
    return _current


def set_current(palette: Palette) -> None:
    global _current
    _current = palette


def pick(setting: str, system_is_dark: bool) -> Palette:
    """`setting` : "system", "light" ou "dark"."""
    dark = system_is_dark if setting == "system" else setting == "dark"
    return VICE_NIGHT if dark else VICE_DAY


def color(value: str, alpha: float = 1.0) -> QColor:
    c = QColor(value)
    c.setAlphaF(alpha)
    return c


def rgba(value: str, alpha: float) -> str:
    c = QColor(value)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {int(alpha * 255)})"


def mix(a: str, b: str, t: float) -> QColor:
    """Mélange : t = 0 donne a, t = 1 donne b."""
    ca, cb = QColor(a), QColor(b)
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * t),
        round(ca.green() + (cb.green() - ca.green()) * t),
        round(ca.blue() + (cb.blue() - ca.blue()) * t),
    )


def stylesheet(p: Palette) -> str:
    select = rgba(p.accent, 0.18 if p.dark else 0.10)
    return f"""
* {{ font-family: "{FONT_UI}", "Segoe UI"; font-size: 13px; }}
QWidget {{ color: {p.text}; }}
QWidget#Root {{ background: {p.bg}; }}
QWidget#PageBody {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QWidget#Rail {{ background: {p.panel}; border-right: 1px solid {p.line}; }}
QLabel {{ background: transparent; }}
QLabel#H1 {{ font-size: 24px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {p.muted}; }}
QLabel[role="faint"] {{ color: {p.faint}; font-size: 12px; }}
QLabel[role="section"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="rowTitle"] {{ font-size: 13.5px; font-weight: 500; }}
QLabel[role="small"] {{ font-size: 12px; color: {p.muted}; }}
QFrame[card="true"] {{ background: {p.raised}; border: 1px solid {p.line}; border-radius: 14px; }}
QFrame[banner="true"] {{ background: {rgba(p.accent, 0.12)}; border: 1px solid {rgba(p.accent, 0.40)}; border-radius: 12px; }}
QFrame[banner="true"] QLabel {{ background: transparent; border: none; }}
QFrame[divider="true"] {{ background: {p.line}; border: none; max-height: 1px; min-height: 1px; }}
QFrame[segment="true"] {{ background: {p.panel}; border: 1px solid {p.line}; border-radius: 11px; }}

QPushButton {{ background: {p.hover}; border: none; border-radius: 10px; padding: 8px 16px; font-weight: 500; }}
QPushButton:hover {{ background: {p.line_strong}; }}
QPushButton:disabled {{ color: {p.faint}; }}
QPushButton[kind="primary"] {{ background: {p.accent}; color: {p.on_accent}; font-weight: 600; padding: 9px 20px; }}
QPushButton[kind="primary"]:hover {{ background: {rgba(p.accent, 0.86)}; }}
QPushButton[kind="ghost"] {{ background: transparent; color: {p.muted}; }}
QPushButton[kind="ghost"]:hover {{ background: {p.hover}; color: {p.text}; }}
QPushButton[kind="seg"] {{ background: transparent; color: {p.muted}; border-radius: 8px; padding: 6px 14px; font-weight: 600; }}
QPushButton[kind="seg"]:hover {{ color: {p.text}; background: {p.hover}; }}
QPushButton[kind="seg"]:checked {{ background: {p.accent}; color: {p.on_accent}; }}
QPushButton[kind="badge"] {{ background: transparent; color: {p.faint}; border-radius: 8px; padding: 3px 8px; font-size: 12px; font-weight: 500; text-align: left; }}
QPushButton[kind="badge"]:hover {{ background: {p.hover}; color: {p.text}; }}
QPushButton[kind="badge"][update="true"] {{ color: {p.accent}; font-weight: 700; }}
QProgressBar {{ background: {p.hover}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 4px; }}
QPushButton[kind="test"] {{ background: {p.hover}; border-radius: 10px; padding: 8px 18px; font-weight: 600; }}
QPushButton[kind="test"]:hover {{ background: {p.line_strong}; }}
QPushButton[kind="test"]:checked {{ background: {p.accent}; color: {p.on_accent}; }}
QLabel[toast="true"] {{ background: {p.text}; color: {p.panel}; border-radius: 12px; padding: 11px 18px; font-weight: 500; }}
QPushButton[kind="step"] {{ background: {p.hover}; border-radius: 8px; padding: 0; font-size: 16px; font-weight: 600; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; }}
QPushButton[kind="caption"] {{ background: transparent; border-radius: 0; padding: 0; color: {p.muted}; font-family: "{FONT_ICONS}", "Segoe MDL2 Assets"; font-size: 10px; min-width: 46px; max-width: 46px; min-height: 40px; max-height: 40px; }}
QPushButton[kind="caption"]:hover {{ background: {select}; color: {p.accent}; }}
QPushButton[kind="caption"][close="true"]:hover {{ background: {p.danger}; color: white; }}

QSlider::groove:horizontal {{ height: 5px; background: {p.hover}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p.accent}, stop:1 {p.accent2}); border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #FFFFFF; border: 2px solid {p.accent}; width: 14px; height: 14px; margin: -7px 0; border-radius: 9px; }}
QSlider::handle:horizontal:hover {{ background: {p.raised}; }}

QComboBox {{ background: {p.hover}; border: none; border-radius: 10px; padding: 7px 34px 7px 12px; min-width: 170px; font-weight: 500; }}
QComboBox:hover {{ background: {p.line_strong}; }}
QComboBox::drop-down {{ border: none; width: 0px; }}
QComboBox QAbstractItemView {{ background: {p.raised}; border: 1px solid {p.line}; border-radius: 8px; padding: 4px; outline: 0; selection-background-color: {select}; selection-color: {p.text}; }}
QLineEdit {{ background: {p.panel}; border: 1px solid {p.line}; border-radius: 9px; padding: 6px 10px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.line_strong}; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {p.faint}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar::handle:vertical:disabled {{ background: transparent; }}

QToolTip {{ background: {p.raised}; color: {p.text}; border: 1px solid {p.line_strong}; padding: 6px 9px; border-radius: 6px; }}
QMenu {{ background: {p.raised}; border: 1px solid {p.line_strong}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 24px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {select}; }}
QMenu::separator {{ height: 1px; background: {p.line}; margin: 6px 8px; }}
QDialog {{ background: {p.bg}; }}
QMessageBox {{ background: {p.bg}; }}
"""
