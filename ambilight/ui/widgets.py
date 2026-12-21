"""Composants visuels dans le style de Terminus : cartes arrondies, contrôles segmentés, interrupteurs."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QColorDialog, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from . import theme
from .theme import FONT_ICONS
from ..i18n import tr


def icon_font(px: int) -> QFont:
    font = QFont(FONT_ICONS)
    font.setStyleHint(QFont.StyleHint.AnyStyle)
    font.setPixelSize(px)
    return font


def text_font(px: float, weight=QFont.Weight.Normal) -> QFont:
    font = QFont(theme.FONT_UI)
    font.setPixelSize(int(px))
    font.setWeight(weight)
    return font


def accent_gradient(rect: QRectF) -> QLinearGradient:
    p = theme.current()
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0.0, QColor(p.accent))
    g.setColorAt(1.0, QColor(p.accent2))
    return g


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def clear_layout(layout) -> None:
    """Retire et détruit les widgets d'une disposition (hide + setParent : ils disparaissent tout de suite)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()


def label(text: str = "", role: str | None = None, wrap: bool = False, name: str | None = None) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def button(text: str, kind: str = "secondary", on_click=None) -> QPushButton:
    btn = QPushButton(text)
    btn.setProperty("kind", kind)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if on_click:
        btn.clicked.connect(lambda _=False: on_click())
    return btn


class Card(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.vbox = QVBoxLayout(self)
        self.vbox.setContentsMargins(0, 0, 0, 0)
        self.vbox.setSpacing(0)


def divider() -> QFrame:
    line = QFrame()
    line.setProperty("divider", True)
    line.setFixedHeight(1)
    return line


class SettingRow(QWidget):
    """Libellé et description à gauche, contrôle à droite, filet en dessous.

    Attention : ne jamais appeler setVisible(True) sur un widget qui n'a pas encore de parent, il
    devient une vraie fenêtre (et clignote à l'écran). On règle donc la visibilité APRÈS l'ajout.
    """

    def __init__(self, title: str, desc: str = "", control: QWidget | None = None, last: bool = False) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(20, 14, 20, 14)
        row.setSpacing(18)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = label(title, "rowTitle")
        self.desc = label(desc, "small", wrap=True)
        texts.addWidget(self.title)
        texts.addWidget(self.desc)
        row.addLayout(texts, 1)
        self.control = control
        if control is not None:
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        outer.addLayout(row)
        self.line = divider()
        outer.addWidget(self.line)
        self.desc.setVisible(bool(desc))       # les widgets ont maintenant un parent
        self.line.setVisible(not last)

    def set_last(self, last: bool) -> None:
        self.line.setVisible(not last)


# ---------------------------------------------------------------------------
class Toggle(QAbstractButton):
    """Interrupteur arrondi, avec glissement."""

    toggledByUser = Signal(bool)

    def __init__(self, checked: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(42, 24)
        self._pos = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self, duration=140, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._move)
        self.toggled.connect(self._animate)
        self.clicked.connect(lambda: self.toggledByUser.emit(self.isChecked()))

    def set_checked_silently(self, value: bool) -> None:
        blocked = self.blockSignals(True)
        self.setChecked(value)
        self.blockSignals(blocked)
        self._pos = 1.0 if value else 0.0
        self.update()

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def _move(self, value) -> None:
        self._pos = float(value)
        self.update()

    def paintEvent(self, _event) -> None:
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.mix(p.line_strong, p.accent, self._pos))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        d = self.height() - 8
        x = 4 + (self.width() - d - 8) * self._pos
        painter.setBrush(QColor(p.on_accent) if self._pos > 0.5 else QColor("#FFFFFF" if not p.dark else p.thumb))
        painter.drawEllipse(QRectF(x, 4, d, d))


class Segmented(QFrame):
    """Choix unique : l'option active est pleine (couleur d'accent)."""

    changed = Signal(object)

    def __init__(self, options: list[tuple[object, str]]) -> None:
        super().__init__()
        self.setProperty("segment", True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[object, QPushButton] = {}
        for value, text in options:
            btn = button(text, "seg")
            btn.setCheckable(True)
            layout.addWidget(btn)
            self._group.addButton(btn)
            self._buttons[value] = btn
            btn.clicked.connect(lambda _=False, v=value: self.changed.emit(v))

    def value(self):
        return next((v for v, b in self._buttons.items() if b.isChecked()), None)

    def set_value(self, value) -> None:
        for v, btn in self._buttons.items():
            btn.setChecked(v == value)


class ValueSlider(QWidget):
    """Curseur avec sa valeur affichée à droite. Émet `changed(float)` en direct."""

    changed = Signal(float)
    STEPS = 1000

    def __init__(self, minimum: float, maximum: float, value: float, fmt: str = "{:.2f}", width: int = 240) -> None:
        super().__init__()
        self.minimum, self.maximum, self.fmt = minimum, maximum, fmt
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.STEPS)
        self.slider.setFixedWidth(width)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.value_label = label("", "muted")
        self.value_label.setFixedWidth(46)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.slider)
        layout.addWidget(self.value_label)
        self.set_value(value)
        self.slider.valueChanged.connect(self._on_slider)

    def _to_value(self, raw: int) -> float:
        return self.minimum + (self.maximum - self.minimum) * raw / self.STEPS

    def _on_slider(self, raw: int) -> None:
        value = self._to_value(raw)
        self.value_label.setText(self.fmt.format(value))
        self.changed.emit(value)

    def set_value(self, value: float) -> None:
        blocked = self.slider.blockSignals(True)
        span = (self.maximum - self.minimum) or 1.0
        self.slider.setValue(round((value - self.minimum) / span * self.STEPS))
        self.slider.blockSignals(blocked)
        self.value_label.setText(self.fmt.format(value))

    def value(self) -> float:
        return self._to_value(self.slider.value())


class Stepper(QWidget):
    """− 16 + : un nombre entier."""

    changed = Signal(int)

    def __init__(self, value: int, minimum: int = 0, maximum: int = 100) -> None:
        super().__init__()
        self.minimum, self.maximum, self._value = minimum, maximum, value
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.minus = button("−", "step")
        self.plus = button("+", "step")
        self.number = label(str(value), "rowTitle")
        self.number.setFixedWidth(30)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (self.minus, self.number, self.plus):
            layout.addWidget(w)
        self.minus.clicked.connect(lambda: self._bump(-1))
        self.plus.clicked.connect(lambda: self._bump(+1))

    def _bump(self, delta: int) -> None:
        new = min(max(self._value + delta, self.minimum), self.maximum)
        if new != self._value:
            self.set_value(new)
            self.changed.emit(new)

    def set_value(self, value: int) -> None:
        self._value = value
        self.number.setText(str(value))

    def value(self) -> int:
        return self._value


class Combo(QComboBox):
    """Liste déroulante avec un chevron dessiné."""

    def __init__(self) -> None:
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.current().muted), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        cx, cy = self.width() - 18, self.height() / 2
        painter.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)])


class ColorPick(QWidget):
    """Pastilles de couleurs proposées + une pastille « personnalisée » (sélecteur de Windows)."""

    changed = Signal(str)

    def __init__(self, value: str, presets: tuple) -> None:
        super().__init__()
        self._value = value
        self._presets = [c for c, _ in presets]
        self._names = {c: n for c, n in presets}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self._swatches: list[_Swatch] = []
        for color, name in presets:
            sw = _Swatch(color, tr(name))
            sw.clicked.connect(lambda _=False, c=color: self._choose(c))
            layout.addWidget(sw)
            self._swatches.append(sw)
        self._custom = _Swatch(None, tr("Autre couleur…"))
        self._custom.clicked.connect(self._pick_custom)
        layout.addWidget(self._custom)
        self.set_value(value)

    def _choose(self, color: str) -> None:
        self.set_value(color)
        self.changed.emit(color)

    def _pick_custom(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._value), self.window(), tr("Choisir une couleur"))
        if chosen.isValid():
            self._choose(chosen.name())

    def set_value(self, value: str) -> None:
        self._value = value.lower()
        for sw in self._swatches:
            sw.selected = sw.color.lower() == self._value
            sw.update()
        is_custom = self._value not in [c.lower() for c in self._presets]
        self._custom.color = self._value if is_custom else None
        self._custom.selected = is_custom
        self._custom.update()


class _Swatch(QAbstractButton):
    def __init__(self, color: str | None, tip: str) -> None:
        super().__init__()
        self.color = color
        self.selected = False
        self.setFixedSize(26, 26)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, _event) -> None:
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        inner = QRectF(4, 4, self.width() - 8, self.height() - 8)
        if self.color:
            painter.setPen(QPen(QColor(p.line_strong), 1))
            painter.setBrush(QColor(self.color))
        else:                                   # « + » : choisir une autre couleur
            painter.setPen(QPen(QColor(p.line_strong), 1.4, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(inner)
        if not self.color:
            painter.setPen(QPen(QColor(p.muted), 1.6))
            c = self.rect().center()
            painter.drawLine(c.x() - 4, c.y(), c.x() + 4, c.y())
            painter.drawLine(c.x(), c.y() - 4, c.x(), c.y() + 4)
        if self.selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(p.accent), 2))
            painter.drawEllipse(QRectF(1.5, 1.5, self.width() - 3, self.height() - 3))


# ---------------------------------------------------------------------------
class NavButton(QAbstractButton):
    """Entrée du rail de navigation : pictogramme + texte, remplie à l'accent quand elle est choisie."""

    def __init__(self, icon: str, text: str) -> None:
        super().__init__()
        self.icon_char = icon
        self.setText(text)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._hover = False

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, _event) -> None:
        r = theme.rail()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(10, 1, -10, -1)
        checked = self.isChecked()
        if checked:
            painter.setBrush(r.select)
        elif self._hover:
            painter.setBrush(r.hover)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, 10, 10)
        fg = QColor(r.select_fg if checked else (r.text if self._hover else r.muted))
        painter.setPen(fg)
        painter.setFont(icon_font(17))
        painter.drawText(QRectF(rect.left() + 12, rect.top(), 24, rect.height()), Qt.AlignmentFlag.AlignCenter,
                         self.icon_char)
        painter.setFont(text_font(14, QFont.Weight.Medium))
        painter.drawText(QRectF(rect.left() + 46, rect.top(), rect.width() - 50, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


class RailToggle(QAbstractButton):
    """« Mode expert » : ligne du rail avec un petit interrupteur, comme dans Terminus."""

    toggledByUser = Signal(bool)

    def __init__(self, icon: str, text: str, checked: bool) -> None:
        super().__init__()
        self.icon_char = icon
        self.setText(text)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(42)
        self._hover = False
        self.clicked.connect(lambda: self.toggledByUser.emit(self.isChecked()))

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, _event) -> None:
        r = theme.rail()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(10, 1, -10, -1)
        on = self.isChecked()
        painter.setPen(Qt.PenStyle.NoPen)
        if self._hover:
            painter.setBrush(r.hover)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 10, 10)
        fg = QColor(r.text if self._hover or on else r.muted)
        painter.setPen(fg)
        painter.setFont(icon_font(17))
        painter.drawText(QRectF(rect.left() + 12, rect.top(), 24, rect.height()), Qt.AlignmentFlag.AlignCenter,
                         self.icon_char)
        painter.setFont(text_font(14, QFont.Weight.Medium))
        painter.drawText(QRectF(rect.left() + 46, rect.top(), rect.width() - 100, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        track = QRectF(rect.right() - 44, rect.center().y() - 9, 32, 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(r.toggle_on if on else r.track))
        painter.drawRoundedRect(track, 9, 9)
        knob = QRectF(track.right() - 15 if on else track.left() + 3, track.top() + 3, 12, 12)
        painter.setBrush(QColor(r.knob_on if on else r.knob_off))
        painter.drawEllipse(knob)


class ModeCard(QAbstractButton):
    """Une carte de mode : pictogramme, titre, description."""

    def __init__(self, mode_cls) -> None:
        super().__init__()
        self.mode_cls = mode_cls
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(132)
        # Minimum en hauteur : les cartes d'une même rangée prennent la hauteur de la plus haute
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.running = False
        self._hover = False

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def needed_height(self, width: int) -> int:
        """La description entière, quelle que soit sa langue : 2 lignes en français, parfois 3 ailleurs."""
        box = QFontMetrics(text_font(12)).boundingRect(QRect(0, 0, max(40, width - 30), 1000),
                                                       int(Qt.TextFlag.TextWordWrap), tr(self.mode_cls.summary))
        return max(132, 86 + box.height() + 14)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        height = self.needed_height(self.width())
        if height != self.minimumHeight():
            self.setMinimumHeight(height)

    def paintEvent(self, _event) -> None:
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        selected = self.isChecked()
        if selected:
            fill = theme.mix(p.raised, p.accent, 0.14 if p.dark else 0.07)
        else:
            fill = QColor(p.hover) if self._hover else QColor(p.raised)
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(p.accent) if selected else QColor(p.line), 1.6 if selected else 1))
        painter.drawRoundedRect(rect, 14, 14)

        tile = QRectF(rect.left() + 16, rect.top() + 16, 38, 38)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent_gradient(tile) if selected else QColor(p.panel))
        painter.drawRoundedRect(tile, 11, 11)
        painter.setPen(QColor(p.on_accent) if selected else QColor(p.muted))
        painter.setFont(icon_font(19))
        painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, self.mode_cls.icon)

        if self.running and selected:           # petit voyant « en cours »
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.ok))
            painter.drawEllipse(QRectF(rect.right() - 22, rect.top() + 18, 8, 8))

        painter.setPen(QColor(p.accent if selected else p.text))
        painter.setFont(text_font(15, QFont.Weight.DemiBold))
        painter.drawText(QRectF(rect.left() + 16, rect.top() + 62, rect.width() - 28, 22),
                         Qt.AlignmentFlag.AlignVCenter, tr(self.mode_cls.title))
        painter.setPen(QColor(p.muted))
        painter.setFont(text_font(12))
        painter.drawText(QRectF(rect.left() + 16, rect.top() + 86, rect.width() - 28, rect.height() - 92),
                         Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, tr(self.mode_cls.summary))


class LedPreview(QWidget):
    """Aperçu : un écran entouré de la bande LED, aux couleurs réellement envoyées."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(240)
        self.positions: list[tuple[float, float]] = []
        self.frame: np.ndarray | None = None

    def set_layout(self, positions: list[tuple[float, float]]) -> None:
        self.positions = positions
        self.update()

    def set_frame(self, frame: np.ndarray | None) -> None:
        self.frame = frame
        self.update()

    def paintEvent(self, _event) -> None:
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        margin_x, margin_y = 46, 34
        screen = QRectF(margin_x, margin_y, self.width() - 2 * margin_x, self.height() - 2 * margin_y)

        # reflet doux de la lumière sur le mur, derrière l'écran
        if self.frame is not None and len(self.frame) and len(self.frame) == len(self.positions):
            for (x, y), (r, g, b) in zip(self.positions, self.frame):
                r, g, b = int(r), int(g), int(b)
                if r + g + b < 30:
                    continue
                center = QPointF(screen.left() + x * screen.width(), screen.top() + y * screen.height())
                glow = QRadialGradient(center, 46)
                glow.setColorAt(0, QColor(int(r), int(g), int(b), 120))
                glow.setColorAt(1, QColor(int(r), int(g), int(b), 0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawEllipse(center, 46, 46)

        painter.setBrush(QColor(p.bg))
        painter.setPen(QPen(QColor(p.line_strong), 1.4))
        painter.drawRoundedRect(screen, 8, 8)
        painter.setPen(QColor(p.faint))
        painter.setFont(icon_font(30))
        painter.drawText(screen, Qt.AlignmentFlag.AlignCenter, "")

        size = 11 if len(self.positions) <= 70 else 8
        for i, (x, y) in enumerate(self.positions):
            cx = screen.left() + x * screen.width()
            cy = screen.top() + y * screen.height()
            if self.frame is not None and i < len(self.frame):
                r, g, b = (int(v) for v in self.frame[i])
                fill = QColor(r, g, b)
            else:
                fill = QColor(p.line)
            painter.setPen(QPen(QColor(p.line_strong), 0.8))
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(cx - size / 2, cy - size / 2, size, size), 3, 3)
        if self.positions:                      # repère de la LED 1 : indique où et dans quel sens la bande démarre
            x, y = self.positions[0]
            dx = 15 if x == 1 else -15 if x == 0 else 0
            dy = 15 if y == 1 else -15 if y == 0 else 0
            painter.setPen(QColor(p.accent))
            painter.setFont(text_font(11, QFont.Weight.Bold))
            c = QPointF(screen.left() + x * screen.width() + dx, screen.top() + y * screen.height() + dy)
            painter.drawText(QRectF(c.x() - 10, c.y() - 8, 20, 16), Qt.AlignmentFlag.AlignCenter, "1")


class StatusDot(QWidget):
    def __init__(self, level: str = "faint") -> None:
        super().__init__()
        self.level = level
        self.setFixedSize(10, 10)

    def set_level(self, level: str) -> None:
        self.level = level
        self.update()

    def paintEvent(self, _event) -> None:
        p = theme.current()
        color = {"ok": p.ok, "warn": p.warn, "danger": p.danger}.get(self.level, p.faint)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(1, 1, 8, 8))


class SavedBadge(QWidget):
    """« ● Enregistré » qui apparaît puis s'efface."""

    def __init__(self) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(StatusDot("ok"))
        layout.addWidget(label(tr("Enregistré"), "small"))
        self._opacity = 0.0
        self._anim = QVariantAnimation(self, duration=1600)
        self._anim.setKeyValueAt(0.0, 0.0)
        self._anim.setKeyValueAt(0.08, 1.0)
        self._anim.setKeyValueAt(0.75, 1.0)
        self._anim.setKeyValueAt(1.0, 0.0)
        self._anim.valueChanged.connect(self._set_opacity)
        self._set_opacity(0.0)

    def _set_opacity(self, value) -> None:
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        effect = self.graphicsEffect()
        if effect is None:
            effect = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(effect)
        effect.setOpacity(float(value))

    def flash(self) -> None:
        self._anim.stop()
        self._anim.start()
