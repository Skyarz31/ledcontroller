"""Assistant de calibration : mires en plein écran, LED qui les reproduisent, réglages en direct.

Les mires s'affichent sur l'écran capturé ; les LED les reproduisent par la vraie chaîne (capture, saturation,
balance des blancs, lissage…), donc ce qu'on règle ici est exactement ce qu'on aura ensuite en Ambilight.
Quelques étapes passent par les tests du contrôleur (ordre des couleurs, départ et sens, côtés) car elles
demandent une image précise sur la bande.
"""
from __future__ import annotations

import html
import logging
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from .. import calibration as cal
from .. import layout
from ..capture import SampleOptions, ScreenSampler
from ..config import SIDES
from ..modes.ambilight_mode import AmbilightMode
from .pages import COLOR_ORDERS, CORNER_LABELS, SIDE_LABELS
from .widgets import Card, Combo, Segmented, SettingRow, Stepper, ValueSlider, button, clear_layout, label, text_font
from ..i18n import later, tr

log = logging.getLogger(__name__)

PARAMS = {p.key: p for p in AmbilightMode.params}
PARAM_LABELS = {p.key: p.label for p in AmbilightMode.params}
PANEL_WIDTH = 780
SETTLE = 0.55                      # secondes d'attente, après un changement de mire, avant de lire la capture
SAMPLES_PER_SWATCH = 3
MEASURE_OPTIONS = SampleOptions(linear=False, vivid=0.0, edge_focus=0.0, black_bars=False)   # lecture « brute »
BACKDROP = QColor("#090B16")
GUIDE = QColor("#2B315C")
LEVEL_COLORS = {"ok": "#3DD68C", "warn": "#F5B14C", "bad": "#FF6B7A", "info": "#8C93C0"}
LEVEL_MARK = {"ok": "OK", "warn": later("À voir"), "bad": later("Problème"), "info": later("Info")}


def target_screen(settings):
    """Le QScreen de l'écran capturé (même taille que celui de mss), sinon l'écran principal."""
    primary = QApplication.primaryScreen()
    try:
        import mss

        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            monitors = sct.monitors
            wanted = settings.monitor
            mon = (next((m for m in monitors[1:] if m.get("is_primary")), monitors[1]) if wanted == "primary"
                   else monitors[wanted])
    except Exception:
        return primary
    same_size = [s for s in QApplication.screens()
                 if abs(s.geometry().width() * s.devicePixelRatio() - mon["width"]) < 3
                 and abs(s.geometry().height() * s.devicePixelRatio() - mon["height"]) < 3]
    for s in same_size:
        if abs(s.geometry().x() * s.devicePixelRatio() - mon["left"]) < 3 and \
                abs(s.geometry().y() * s.devicePixelRatio() - mon["top"]) < 3:
            return s
    return same_size[0] if same_size else primary


class CalibrationWindow(QWidget):
    """Plein écran sur l'écran capturé : la mire en fond, le panneau de réglage au centre."""

    done = Signal(bool)            # True : réglages gardés ; False : annulés (tout est remis comme avant)

    def __init__(self, services, windowed: bool = False, sampler_factory=None) -> None:
        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        if not windowed:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.setWindowTitle(tr("Calibration"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.sv = services
        self._windowed = windowed
        self._factory = sampler_factory or (lambda: ScreenSampler(services.settings))
        self.snapshot = cal.take_snapshot(services.settings, services.state)
        self._prior_power = services.controller.power
        self._finished = False
        self.index = 0
        self._t = 0.0                                  # secondes depuis le début de l'étape
        self._swatch = -1
        self._color = [0.0, 0.0, 0.0]                  # couleur affichée (fondu)
        self._target = (0, 0, 0)
        self._last = time.monotonic()
        self._m: dict | None = None                    # mesure automatique en cours
        self.measures: list[cal.Measure] = []
        self.report: list[cal.Line] = []
        self.controls: dict[str, object] = {}

        self.panel = Card(self)
        self.panel.setFixedWidth(PANEL_WIDTH)
        self._build_shell()

        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._tick)
        self.sv.notice.connect(self._notice)
        self._go(0)

    # -- construction ----------------------------------------------------------
    def _build_shell(self) -> None:
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(24, 20, 24, 6)
        hl.setSpacing(5)
        self.counter = label("", "small")
        self.title = label("")
        self.title.setFont(text_font(20, QFont.Weight.DemiBold))
        self.title.setStyleSheet("font-size: 21px; font-weight: 600;")
        self.text = label("", wrap=True)
        self.pill = label("", "rowTitle")
        self.report_label = label("", wrap=True)
        self.report_label.setTextFormat(Qt.TextFormat.RichText)
        for w in (self.counter, self.title, self.text, self.pill, self.report_label):
            hl.addWidget(w)
        self.panel.vbox.addWidget(head)

        self.rows = QWidget()
        self.rows_layout = QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 6, 0, 0)
        self.rows_layout.setSpacing(0)
        self.panel.vbox.addWidget(self.rows)

        self.hint = label("", "small", wrap=True)
        self.hint.setContentsMargins(24, 0, 24, 0)
        self.panel.vbox.addWidget(self.hint)

        nav = QWidget()
        nl = QHBoxLayout(nav)
        nl.setContentsMargins(20, 12, 20, 18)
        nl.setSpacing(8)
        self.cancel_btn = button(tr("Annuler (Échap)"), "ghost", lambda: self.finish(False))
        self.again_btn = button(tr("Relancer la mesure"), "secondary", self._start_measure)
        self.back_btn = button(tr("Précédent"), "secondary", lambda: self._go(self.index - 1))
        self.next_btn = button(tr("Suivant"), "primary", self._next)
        nl.addWidget(self.cancel_btn)
        nl.addStretch(1)
        nl.addWidget(self.again_btn)
        nl.addWidget(self.back_btn)
        nl.addWidget(self.next_btn)
        self.panel.vbox.addWidget(nav)

    @property
    def step(self) -> cal.Step:
        return cal.STEPS[self.index]

    def _rebuild(self) -> None:
        step = self.step
        self.controls.clear()
        clear_layout(self.rows_layout)
        built = [row for c in step.controls if (row := self._make_row(c)) is not None]
        for i, row in enumerate(built):
            self.rows_layout.addWidget(row)
            row.set_last(i == len(built) - 1)
        self.counter.setText(tr("Étape {} sur {}", self.index + 1, len(cal.STEPS)))
        self.title.setText(tr(step.title))
        self.text.setText(tr(step.text))
        self.report_label.setVisible(step.how in ("measure", "summary"))
        self.report_label.setText("")
        self.pill.setVisible(step.how in ("capture", "test", "measure"))
        self.again_btn.setVisible(step.how == "measure")
        self.back_btn.setEnabled(self.index > 0)
        last = self.index == len(cal.STEPS) - 1
        self.next_btn.setText(tr("Garder ces réglages") if last else tr("Suivant"))
        self.cancel_btn.setText(tr("Annuler tout") if last else tr("Annuler (Échap)"))
        self.hint.setText("")
        self._fit_panel()

    def _make_row(self, c: cal.Control) -> SettingRow | None:
        sv, s = self.sv, self.sv.settings
        if c.kind == "param":
            p = PARAMS[c.key]
            slider = ValueSlider(p.min, p.max, sv.state.modes["ambilight"][c.key], p.fmt, width=230)
            slider.changed.connect(lambda v, key=c.key: self._set_param(key, v))
            self.controls[c.key] = slider
            return SettingRow(tr(p.label), tr(p.desc) if p.desc else "", slider)
        if c.kind == "brightness":
            slider = ValueSlider(0.05, 1.0, sv.state.brightness, "{:.0%}", width=230)
            slider.changed.connect(sv.set_brightness)
            self.controls["brightness"] = slider
            return SettingRow(tr("Luminosité générale"), tr("La même que sur la page Modes"), slider)
        if c.kind == "order":
            combo = Combo()
            for o in COLOR_ORDERS:
                combo.addItem(o, o)
            combo.setCurrentIndex(max(0, combo.findData(s.color_order)))
            combo.currentIndexChanged.connect(lambda _: self._update(color_order=combo.currentData()))
            self.controls["order"] = combo
            return SettingRow(tr("Ordre des couleurs"), tr("Le rouge s'allume en vert ? Essaie GRB."), combo)
        if c.kind == "corner":
            combo = Combo()
            for corner in layout.CORNERS:
                combo.addItem(tr(CORNER_LABELS[corner]), corner)
            start = layout.describe_start(s)
            combo.setCurrentIndex(max(0, combo.findData(start[0] if start else "top-left")))
            combo.currentIndexChanged.connect(lambda _: self._set_start(corner=combo.currentData()))
            self.controls["corner"] = combo
            return SettingRow(tr("Où est la LED rouge (n° 1) ?"), tr("Le coin de l'écran où commence la bande"), combo)
        if c.kind == "direction":
            seg = Segmented([(True, tr("Horaire")), (False, tr("Antihoraire"))])
            start = layout.describe_start(s)
            seg.set_value(start[1] if start else True)
            seg.changed.connect(lambda d: self._set_start(clockwise=d))
            self.controls["direction"] = seg
            return SettingRow(tr("Sens de la bande"), tr("Le point blanc tourne dans ce sens autour de l'écran"), seg)
        if c.kind == "counts":
            box = QWidget()
            bl = QHBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(14)
            for side in SIDES:
                col = QVBoxLayout()
                col.setSpacing(3)
                col.addWidget(label(tr(SIDE_LABELS[side]), "small"), 0, Qt.AlignmentFlag.AlignHCenter)
                st = Stepper(s.leds_on(side), 0, 120)
                st.changed.connect(lambda v, sd=side: self._set_count(sd, v))
                col.addWidget(st)
                bl.addLayout(col)
                self.controls[f"count_{side}"] = st
            return SettingRow(tr("Nombre de LED"), "", box)
        return None

    def _fit_panel(self) -> None:
        """Hauteur du panneau = celle de ses textes une fois passés à la ligne à cette largeur."""
        lay = self.panel.layout()
        lay.activate()
        height = lay.heightForWidth(PANEL_WIDTH) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.panel.setFixedHeight(max(height, lay.sizeHint().height()))
        self._center_panel()

    def _center_panel(self) -> None:
        self.panel.move(max(0, (self.width() - self.panel.width()) // 2), max(0, (self.height() - self.panel.height()) // 2))

    # -- réglages ---------------------------------------------------------------
    def _set_param(self, key: str, value: float) -> None:
        self.sv.state.set_param("ambilight", key, value)
        self.sv.touch_state()

    def _update(self, **changes) -> None:
        if self.sv.update_settings(**changes):
            self._reapply()

    def _set_start(self, corner: str | None = None, clockwise: bool | None = None) -> None:
        current = layout.describe_start(self.sv.settings) or ("top-left", True)
        order, reverse = layout.strip_from_start(corner or current[0], current[1] if clockwise is None else clockwise)
        self._update(side_order=order, reverse_strip=reverse)

    def _set_count(self, side: str, value: int) -> None:
        self._update(**{f"leds_{side}": value})
        for sd in SIDES:                                   # une valeur refusée revient en arrière à l'écran
            stepper = self.controls.get(f"count_{sd}")
            if stepper is not None:
                stepper.set_value(self.sv.settings.leds_on(sd))

    def _notice(self, message: str) -> None:
        self.hint.setText(message)

    # -- navigation ----------------------------------------------------------------
    def _next(self) -> None:
        if self.index == len(cal.STEPS) - 1:
            self.finish(True)
        else:
            self._go(self.index + 1)

    def _go(self, index: int) -> None:
        self._end_measure()
        self.index = max(0, min(index, len(cal.STEPS) - 1))
        self._t, self._swatch = 0.0, -1
        self._rebuild()
        step = self.step
        if step.how in ("capture", "measure", "summary"):
            self._ensure_ambilight()
        else:
            self.sv.controller.stop_test()
        if step.how == "test" and step.test == "chase":
            self.sv.controller.run_test("chase")
        if step.how == "measure":
            self._start_measure()
        elif step.how == "summary":
            self._show_summary()
        else:
            self._show_swatch(0, instant=True)
        if not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()
        self.update()

    def _ensure_ambilight(self) -> None:
        """L'Ambilight réel doit tourner pour que les LED reproduisent la mire."""
        c = self.sv.controller
        if c.testing:
            c.stop_test()
        if self.sv.state.mode != "ambilight" or not c.power:
            self.sv.select_mode("ambilight", power_on=True)

    # -- mires ------------------------------------------------------------------------
    def _items(self) -> list[tuple[str, object]]:
        """Ce qui défile dans l'étape : (nom affiché, valeur)."""
        step = self.step
        if step.how == "test" and step.test == "range":
            ranges = cal.side_ranges(self.sv.settings)
            return [(tr("{} : {} LED", tr(cal.SIDE_NAMES[side]), ranges[side][1]), side)
                    for side in cal.lit_sides(self.sv.settings)]
        if step.how == "test" and step.test == "chase":
            return [(tr("un point blanc depuis la LED 1"), None)]
        return [(tr(name), rgb) for name, rgb in step.swatches]

    def _show_swatch(self, index: int, instant: bool = False) -> None:
        items = self._items()
        if not items:
            self.pill.setText(tr("Aucun côté équipé"))
            return
        self._swatch = index % len(items)
        name, value = items[self._swatch]
        self.pill.setText(tr("À l'écran : {}", name))
        step = self.step
        if step.how == "test" and step.test == "solid":
            self.sv.controller.run_test("solid", color=value)
        elif step.how == "test" and step.test == "range":
            first, count = cal.side_ranges(self.sv.settings)[value]
            self.sv.controller.run_test("range", color=cal.BLUE, index=first, count=count)
        if isinstance(value, tuple):
            self._target = value
            if instant or step.fade <= 0:
                self._color = [float(v) for v in value]

    def _reapply(self) -> None:
        """Les réglages du matériel ont changé : on redessine la mire en cours (côtés, nombre de LED…)."""
        if self.step.how == "test" and self.step.test in ("range", "solid") and self._swatch >= 0:
            self._show_swatch(self._swatch, instant=True)
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(now - self._last, 0.2)
        self._last = now
        self._t += dt
        step = self.step
        if step.how == "measure":
            self._measure_tick(dt)
        elif step.how in ("capture", "test"):
            items = self._items()
            if len(items) > 1:
                wanted = int(self._t // step.period) % len(items)
                if wanted != self._swatch:
                    self._show_swatch(wanted)
        if step.fade > 0 and step.how in ("capture", "test"):
            k = 1.0 - math.exp(-dt / max(step.fade / 3.0, 1e-3))
            for i in range(3):
                self._color[i] += (self._target[i] - self._color[i]) * k
        self.update()

    # -- dessin ----------------------------------------------------------------------------
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._center_panel()

    def _qcolor(self) -> QColor:
        return QColor(*[int(round(min(max(c, 0.0), 255.0))) for c in self._color])

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        step, w, h = self.step, self.width(), self.height()
        if step.how == "summary":
            grad = QLinearGradient(0, 0, w, 0)
            for i in range(8):
                grad.setColorAt(i / 7, QColor.fromHsvF((i / 7) % 1.0, 1.0, 1.0))
            p.fillRect(self.rect(), QBrush(grad))
        elif step.how == "test" and step.test in ("chase", "range"):
            p.fillRect(self.rect(), BACKDROP)
            self._paint_guides(p, w, h)
        else:
            p.fillRect(self.rect(), self._qcolor())

    def _positions(self, w: int, h: int) -> list[QPointF]:
        margin = 28
        return [QPointF(margin + x * (w - 2 * margin), margin + y * (h - 2 * margin))
                for x, y in layout.led_positions(self.sv.settings)]

    def _paint_guides(self, p: QPainter, w: int, h: int) -> None:
        points = self._positions(w, h)
        if not points:
            return
        s = self.sv.settings
        p.setPen(Qt.PenStyle.NoPen)
        if self.step.test == "chase":
            p.setBrush(GUIDE)
            for pt in points:
                p.drawEllipse(pt, 4.0, 4.0)
            test = self.sv.controller.test
            t = test.t if test is not None else self._t
            head = int(t // 0.12) % len(points)
            glow = QColor(255, 255, 255, 60)
            p.setBrush(glow)
            p.drawEllipse(points[head], 22.0, 22.0)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(points[head], 10.0, 10.0)
            p.setBrush(QColor("#FF3B3B"))                       # la LED 1 : repère du départ
            p.drawEllipse(points[0], 9.0, 9.0)
            p.setPen(QColor("#FF9A9A"))
            p.setFont(text_font(13, QFont.Weight.DemiBold))
            p.drawText(QRectF(points[0].x() - 20, points[0].y() - 34, 40, 20), Qt.AlignmentFlag.AlignCenter, "1")
            return
        # range : le côté qui s'allume, en grand, avec son bord entier en repère
        items = self._items()
        if not items or self._swatch < 0:
            return
        side = items[self._swatch % len(items)][1]
        ranges = cal.side_ranges(s)
        first, count = ranges[side]
        edge = QPen(QColor(0, 90, 255, 70), 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        corners = {"top": ((28, 28), (w - 28, 28)), "right": ((w - 28, 28), (w - 28, h - 28)),
                   "bottom": ((w - 28, h - 28), (28, h - 28)), "left": ((28, h - 28), (28, 28))}[side]
        p.setPen(edge)
        p.drawLine(QPointF(*corners[0]), QPointF(*corners[1]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GUIDE)
        for pt in points:
            p.drawEllipse(pt, 4.0, 4.0)
        p.setBrush(QColor(*cal.BLUE))
        for pt in points[first - 1:first - 1 + count]:
            p.drawEllipse(pt, 8.0, 8.0)

    # -- mesure automatique --------------------------------------------------------------------
    def _start_measure(self) -> None:
        self._end_measure()
        self.measures, self.report = [], []
        self.report_label.setText("<i>" + tr("Mesure en cours…") + "</i>")
        self._m = {"i": -1, "t": 0.0, "times": [], "problem": "", "sampler": None}
        try:
            sampler = self._factory()
            sampler.__enter__()
            sampler.options = MEASURE_OPTIONS
            self._m["sampler"] = sampler
        except Exception as exc:
            log.warning("mesure de la capture impossible : %s", exc)
            self._m["problem"] = str(exc) or exc.__class__.__name__
        self.next_btn.setEnabled(False)
        self.again_btn.setEnabled(False)

    def _end_measure(self) -> None:
        m, self._m = self._m, None
        if m is not None and m.get("sampler") is not None:
            try:
                m["sampler"].__exit__(None, None, None)
            except Exception:
                pass
        self.next_btn.setEnabled(True)
        self.again_btn.setEnabled(True)

    def _measure_tick(self, dt: float) -> None:
        m = self._m
        if m is None:
            return
        if m["problem"]:
            return self._finish_measure()
        m["t"] += dt
        if m["i"] >= 0 and m["t"] < SETTLE:
            return
        if m["i"] >= 0:
            self._take_measure()
        m["i"] += 1
        m["t"] = 0.0
        if m["i"] >= len(cal.MEASURE_SWATCHES):
            return self._finish_measure()
        name, rgb = cal.MEASURE_SWATCHES[m["i"]]
        self._target, self._color = rgb, [float(v) for v in rgb]      # d'un coup : on mesure l'image stable
        self.pill.setText(tr("À l'écran : {}", name))

    def _take_measure(self) -> None:
        m = self._m
        name, rgb = cal.MEASURE_SWATCHES[m["i"]]
        strip = None
        try:
            for _ in range(SAMPLES_PER_SWATCH):
                started = time.perf_counter()
                strip = m["sampler"].sample()
                m["times"].append((time.perf_counter() - started) * 1000.0)
        except Exception as exc:
            log.warning("mesure de la capture : %s", exc)
            m["problem"] = str(exc) or exc.__class__.__name__
            return
        self.measures.append(cal.measure(name, rgb, strip))

    def _finish_measure(self) -> None:
        m = self._m
        c, s = self.sv.controller, self.sv.settings
        times = m["times"] if m else []
        capture_ms = (sum(times) / len(times)) if times else None
        info = c.info
        self.report = cal.build_report(
            self.measures, capture_ms, s.fps, c.status.fps, c.status.connected,
            demo="démo" in c.status.device, lamps=c.lamps, configured=s.total_leds,
            firmware=info.version_text if info else "", problem=m["problem"] if m else "")
        self._end_measure()
        self._show_report()

    def _show_report(self) -> None:
        rows = []
        for line in self.report:
            color = LEVEL_COLORS[line.level]
            rows.append(f'<p style="margin:4px 0"><b style="color:{color}">{tr(LEVEL_MARK[line.level])}</b>'
                        f"&nbsp;·&nbsp; {html.escape(line.text)}</p>")
        self.report_label.setText("".join(rows))
        self._fit_panel()

    # -- bilan ---------------------------------------------------------------------------------
    def _show_summary(self) -> None:
        diff = cal.changes(self.snapshot, self.sv.settings, self.sv.state, PARAM_LABELS)
        if diff:
            rows = "".join(f'<p style="margin:3px 0">• <b>{html.escape(name)}</b> : {html.escape(old)} → {html.escape(new)}</p>'
                           for name, old, new in diff)
        else:
            rows = "<p>" + tr("Aucun réglage n'a été modifié.") + "</p>"
        self.report_label.setText(rows)
        self._fit_panel()

    # -- fin -----------------------------------------------------------------------------------------
    def finish(self, keep: bool) -> None:
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        self._end_measure()
        try:
            self.sv.notice.disconnect(self._notice)
        except (RuntimeError, TypeError):
            pass
        sv = self.sv
        sv.controller.stop_test()
        if keep:
            sv.state.last_calibration = time.time()
            sv.touch_state()
        else:
            self._restore()
        sv.select_mode(self.snapshot["mode"], power_on=False)
        sv.set_power(self._prior_power)
        sv.flush()
        self.done.emit(keep)
        self.close()

    def _restore(self) -> None:
        sv, snap = self.sv, self.snapshot
        current = {k: getattr(sv.settings, k) for k in cal.SETTING_KEYS}
        if current != snap["settings"]:
            sv.update_settings(**snap["settings"])
        for key, value in snap["params"].items():
            sv.state.set_param("ambilight", key, value)
        sv.set_brightness(snap["brightness"])
        sv.touch_state()

    def closeEvent(self, event) -> None:
        if not self._finished:                         # fermée autrement que par un bouton : on annule
            self.finish(False)
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.finish(False)
        elif key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.next_btn.isEnabled():
            self._next()
        elif key == Qt.Key.Key_Backspace and self.index > 0:
            self._go(self.index - 1)
        else:
            super().keyPressEvent(event)

    # -- affichage -------------------------------------------------------------------------------------
    def open(self) -> None:
        """Affiche la fenêtre : plein écran sur l'écran capturé (ou 1280×720 pour les tests)."""
        if self._windowed:
            self.resize(1280, 720)
            self.show()
        else:
            screen = target_screen(self.sv.settings)
            self.setScreen(screen)
            self.setGeometry(screen.geometry())
            self.show()
            self.raise_()
            self.activateWindow()
        self.setFocus()
        self._center_panel()
