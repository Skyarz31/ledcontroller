"""Thèmes, repris tels quels de Quai (couleurs exactes de Terminus) :

  vice   = Vice City, l'identité Terminus : bleu pâle #395FCE et rose #FF8395 du logo GTA VI, clair et plat,
           avec le rail de navigation en bleu (texte blanc, sélection rose) ;
  system = suit le mode clair/sombre de Windows (Clair ou Sombre neutres) ;
  light  = Clair neutre (Snow) ; dark = Sombre neutre (Midnight), gris/noir sans teinte Vice City.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor

FONT_UI = "Segoe UI Variable Text"
FONT_ICONS = "Segoe Fluent Icons"
THEMES = ("vice", "system", "light", "dark")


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
    select: str = ""              # fond d'une sélection (vide : l'accent, transparent)

    @property
    def blue_rail(self) -> bool:
        """Vice City met le bleu sur le rail lui-même (texte blanc, sélection rose)."""
        return self.name.startswith("vice")

    @property
    def selection(self) -> str:
        return self.select or rgba(self.accent, 0.18 if self.dark else 0.10)


SNOW = Palette(
    "snow", False, bg="#F6F6F9", panel="#ECECF1", raised="#FFFFFF", hover="#E5E5EB",
    line="#E0E0E7", line_strong="#C6C6CE", text="#1D1D1F", muted="#6C6C72", faint="#9B9BA3",
    accent="#0071E3", on_accent="#FFFFFF", danger="#E5372E", warn="#B38600", ok="#248A3D",
    thumb="#FFFFFF", accent2="#0071E3",
)

MIDNIGHT = Palette(
    "midnight", True, bg="#1C1C1E", panel="#252527", raised="#2C2C2E", hover="#3A3A3C",
    line="#38383B", line_strong="#545458", text="#F5F5F7", muted="#9A9AA1", faint="#68686E",
    accent="#0A84FF", on_accent="#FFFFFF", danger="#FF453A", warn="#FFD60A", ok="#30D158",
    thumb="#636366", accent2="#0A84FF",
)

# Vice City = les deux couleurs du logo GTA VI : bleu #395FCE et rose #FF8395. Clair et plat (ni néon, ni violet,
# ni bleu nuit) : fenêtre bleu pâle, cartes blanches, bleu pour tout ce qui est « actif », rose pour la sélection.
VICE = Palette(
    "vice-day", False, bg="#E4EBFF", panel="#D3DEFC", raised="#FFFFFF", hover="#D9E3FF",
    line="#C3D1F5", line_strong="#97ACE6", text="#101B45", muted="#45558F", faint="#7A89BA",
    accent="#395FCE", on_accent="#FFFFFF", danger="#C23A2E", warn="#A86200", ok="#1E8A6E",
    thumb="#395FCE", accent2="#FF8395", select="rgba(255, 131, 149, 66)",
)
VICE_DAY = VICE_NIGHT = VICE          # anciens noms

_current = VICE


def current() -> Palette:
    return _current


def set_current(palette: Palette) -> None:
    global _current
    _current = palette


def pick(setting: str, system_is_dark: bool) -> Palette:
    """`setting` : "vice", "system", "light" ou "dark"."""
    if setting == "vice":
        return VICE
    if setting == "light":
        return SNOW
    if setting == "dark":
        return MIDNIGHT
    return MIDNIGHT if system_is_dark else SNOW


@dataclass(frozen=True)
class RailColors:
    """Couleurs du rail de navigation : celles du thème, ou bleu/blanc/rose pour Vice City."""
    bg: str
    text: str
    muted: str
    hover: QColor
    select: QColor
    select_fg: str
    track: str
    toggle_on: str
    knob_on: str
    knob_off: str
    tile_from: str
    tile_to: str
    tile_fg: str


def rail(p: Palette | None = None) -> RailColors:
    p = p or _current
    if p.blue_rail:
        return RailColors(bg=p.accent, text="#FFFFFF", muted="#FFFFFF", hover=color("#FFFFFF", 40 / 255),
                          select=QColor(p.accent2), select_fg=p.text, track=rgba_color("#FFFFFF", 90),
                          toggle_on=p.accent2, knob_on="#FFFFFF", knob_off="#FFFFFF",
                          tile_from="#FFFFFF", tile_to=p.accent2, tile_fg=p.accent)
    return RailColors(bg=p.panel, text=p.text, muted=p.muted, hover=QColor(p.hover),
                      select=color(p.accent, 0.18 if p.dark else 0.10), select_fg=p.accent, track=p.line_strong,
                      toggle_on=p.accent, knob_on=p.on_accent, knob_off=p.thumb if p.dark else "#FFFFFF",
                      tile_from=p.accent, tile_to=p.accent2, tile_fg=p.on_accent)


def rgba_color(value: str, alpha: int) -> str:
    """#rrggbb + opacité 0-255 -> « #aarrggbb » (format accepté par QColor)."""
    c = QColor(value)
    return f"#{alpha:02x}{c.red():02x}{c.green():02x}{c.blue():02x}"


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
    select = p.selection
    r = rail(p)
    return f"""
* {{ font-family: "{FONT_UI}", "Segoe UI", "Microsoft YaHei UI", "Microsoft JhengHei UI", "Malgun Gothic"; font-size: 13px; }}
QWidget {{ color: {p.text}; }}
QWidget#Root {{ background: {p.bg}; }}
QWidget#PageBody {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QWidget#Rail {{ background: {r.bg}; border-right: 1px solid {r.bg if p.blue_rail else p.line}; }}
QWidget#Rail QLabel {{ color: {r.muted}; }}
QWidget#Rail QPushButton[kind="badge"] {{ color: {r.muted}; }}
QWidget#Rail QPushButton[kind="badge"]:hover {{ background: {rgba("#FFFFFF", 0.16) if p.blue_rail else p.hover}; color: {r.text}; }}
QWidget#Rail QPushButton[kind="badge"][update="true"] {{ color: {r.select_fg if p.blue_rail else p.accent}; background: {p.accent2 if p.blue_rail else "transparent"}; }}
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
