"""Les pages de l'application : Modes, Matériel, Système, Vérifications, À propos."""
from __future__ import annotations

import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (QGridLayout, QMessageBox, QHBoxLayout, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from .. import i18n, layout, paths, system
from ..checks import Check, run_checks
from ..config import SIDES
from ..modes import MODE_BY_ID, MODES
from . import theme
from .services import Services
from .widgets import (Card, ColorPick, Combo, LedPreview, ModeCard, Segmented, SettingRow, SavedBadge, Stepper,
                      StatusDot, Toggle, ValueSlider, button, clear_layout, divider, label)
from ..i18n import later, tr


class Page(QWidget):
    """Une page qui défile : titre, sous-titre, indicateur « Enregistré », puis le contenu."""

    def __init__(self, services: Services, title: str, subtitle: str) -> None:
        super().__init__()
        self.sv = services
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)   # largeur identique sur toutes les pages
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("PageBody")
        scroll.setWidget(body)
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(34, 4, 30, 28)
        self.body.setSpacing(0)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(3)
        titles.addWidget(label(title, name="H1"))
        titles.addWidget(label(subtitle, "muted"))
        head.addLayout(titles, 1)
        self.badge = SavedBadge()
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        self.body.addLayout(head)
        self.body.addSpacing(18)
        services.saved.connect(self.badge.flash)

    def section(self, text: str, top: int = 22) -> None:
        self.body.addSpacing(top)
        self.body.addWidget(label(text, "section"))
        self.body.addSpacing(9)

    def add_card(self, rows: list[SettingRow]) -> Card:
        card = Card()
        for i, row in enumerate(rows):
            row.set_last(i == len(rows) - 1)
            card.vbox.addWidget(row)
        self.body.addWidget(card)
        return card

    def finish(self) -> None:
        self.body.addStretch(1)


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------
class _Always:
    """Ligne qui n'est pas un réglage du mode : toujours visible."""

    @staticmethod
    def is_visible(params: dict) -> bool:
        return True


class ParamPanel(Card):
    """Les réglages du mode choisi, générés à partir de la description de ses paramètres."""

    def __init__(self, services: Services) -> None:
        super().__init__()
        self.sv = services
        self.controls: dict[str, tuple] = {}
        self.mode_cls = None
        self.rows: list[tuple] = []

    def show_mode(self, mode_cls) -> None:
        self.mode_cls = mode_cls
        clear_layout(self.vbox)
        self.controls.clear()
        self.rows.clear()
        params = self.sv.state.modes[mode_cls.id]
        for p in mode_cls.params:
            if p.expert and not self.sv.state.expert:
                continue
            control = self._make_control(p, params[p.key])
            row = SettingRow(tr(p.label), tr(p.desc) if p.desc else "", control)
            self.vbox.addWidget(row)
            self.controls[p.key] = (p, control)
            self.rows.append((p, row))
        if mode_cls.id == "ambilight":
            shortcut = SettingRow(tr("Calibration guidée"), tr("Règle les couleurs, le noir, le blanc et la vitesse avec des "
                                  "images de test affichées en plein écran."),
                                  button(tr("Calibrer"), "secondary", lambda: self.window().open_calibration()))
            self.vbox.addWidget(shortcut)
            self.rows.append((_Always, shortcut))
        self._update_visibility()

    def _make_control(self, p, value):
        if p.kind == "slider":
            c = ValueSlider(p.min, p.max, value, p.fmt)
            c.changed.connect(lambda v, key=p.key: self._changed(key, v))
        elif p.kind == "toggle":
            c = Toggle(value)
            c.toggledByUser.connect(lambda v, key=p.key: self._changed(key, v))
        elif p.kind == "choice":
            c = Segmented([(v, tr(text)) for v, text in p.options])
            c.set_value(value)
            c.changed.connect(lambda v, key=p.key: self._changed(key, v))
        else:
            c = ColorPick(value, p.options)
            c.changed.connect(lambda v, key=p.key: self._changed(key, v))
        return c

    def _changed(self, key: str, value) -> None:
        mode_id = self.mode_cls.id
        self.sv.state.set_param(mode_id, key, value)
        param = self.controls[key][0]
        if param.kind == "choice" and value in param.applies:
            for k, v in param.applies[value].items():
                self.sv.state.set_param(mode_id, k, v)
            self._refresh_values()
        self._update_visibility()
        self.sv.touch_state()

    def _refresh_values(self) -> None:
        params = self.sv.state.modes[self.mode_cls.id]
        for key, (p, control) in self.controls.items():
            value = params[key]
            if isinstance(control, Toggle):
                control.set_checked_silently(value)
            else:
                control.set_value(value)

    def _update_visibility(self) -> None:
        params = self.sv.state.modes[self.mode_cls.id]
        visible = [(p, row) for p, row in self.rows if p.is_visible(params)]
        for p, row in self.rows:
            row.setVisible(p.is_visible(params))
        for i, (p, row) in enumerate(visible):
            row.set_last(i == len(visible) - 1)


class ModesPage(Page):
    def __init__(self, services: Services) -> None:
        super().__init__(services, tr("Modes"), tr("Choisis ce que font tes LED."))
        sv = services

        top = QHBoxLayout()
        top.setSpacing(16)
        self.preview_card = Card()
        pv = QVBoxLayout()
        pv.setContentsMargins(14, 10, 14, 12)
        self.preview = LedPreview()
        pv.addWidget(self.preview)
        status_row = QHBoxLayout()
        status_row.setContentsMargins(6, 0, 0, 0)
        self.status_dot = StatusDot()
        self.status_text = label("", "small", wrap=True)
        self.status_text.setMinimumWidth(0)        # un message long passe à la ligne au lieu d'élargir la carte
        self.status_text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        status_row.addWidget(self.status_dot, 0, Qt.AlignTop)
        status_row.addSpacing(6)
        status_row.addWidget(self.status_text, 1)
        pv.addLayout(status_row)
        self.preview_card.vbox.addLayout(pv)
        top.addWidget(self.preview_card, 1)

        master = Card()
        master.setFixedWidth(300)
        mv = QVBoxLayout()
        mv.setContentsMargins(20, 18, 20, 18)
        mv.setSpacing(14)
        power_row = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(tr("Lumière"), "rowTitle"))
        self.power_text = label("", "small")
        texts.addWidget(self.power_text)
        power_row.addLayout(texts, 1)
        self.power = Toggle(False)
        power_row.addWidget(self.power)
        mv.addLayout(power_row)
        mv.addWidget(divider())
        mv.addWidget(label(tr("Luminosité"), "rowTitle"))
        self.brightness = ValueSlider(0.0, 1.0, sv.state.brightness, "{:.0%}", width=190)
        mv.addWidget(self.brightness)
        mv.addStretch(1)
        mv.addWidget(label(tr("Ctrl + Alt + L  allume / éteint\nCtrl + Alt + M  mode suivant\nCtrl + Alt + ↑ ↓  luminosité"),
                           "faint", wrap=True))
        master.vbox.addLayout(mv)
        top.addWidget(master)
        self.body.addLayout(top)

        self.section(tr("Modes"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        self.cards: dict[str, ModeCard] = {}
        for i, mode_cls in enumerate(MODES):
            card = ModeCard(mode_cls)
            card.clicked.connect(lambda _=False, m=mode_cls.id: sv.select_mode(m))
            grid.addWidget(card, i // 4, i % 4)
            self.cards[mode_cls.id] = card
        for c in range(4):
            grid.setColumnStretch(c, 1)
        self.body.addLayout(grid)

        self.settings_title = label("", "section")
        self.body.addSpacing(26)
        self.body.addWidget(self.settings_title)
        self.body.addSpacing(9)
        self.panel = ParamPanel(sv)
        self.body.addWidget(self.panel)
        self.mode_note = label("", "small", wrap=True)
        self.body.addSpacing(8)
        self.body.addWidget(self.mode_note)
        self.finish()

        self.power.toggledByUser.connect(sv.set_power)
        self.brightness.changed.connect(sv.set_brightness)
        sv.power_changed.connect(self._sync_power)
        sv.mode_changed.connect(self._sync_mode)
        sv.brightness_changed.connect(lambda v: self.brightness.set_value(v))
        sv.expert_changed.connect(lambda _: self.panel.show_mode(MODE_BY_ID[sv.state.mode]))
        sv.layout_changed.connect(self._sync_layout)

        self._sync_mode(sv.state.mode)
        self._sync_power(sv.controller.power)
        self._sync_layout()
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _sync_layout(self) -> None:
        self.preview.set_layout(layout.led_positions(self.sv.settings))

    def _sync_power(self, on: bool) -> None:
        self.power.set_checked_silently(on)
        self.power_text.setText(tr("Allumée") if on else tr("Éteinte"))

    def _sync_mode(self, mode_id: str) -> None:
        mode_cls = MODE_BY_ID[mode_id]
        self.cards[mode_id].setChecked(True)
        self.settings_title.setText(tr("Réglages · {}", tr(mode_cls.title)))
        self.panel.show_mode(mode_cls)

    def _tick(self) -> None:
        c = self.sv.controller
        self.preview.set_frame(c.last_frame)
        for mode_id, card in self.cards.items():
            running = c.power and mode_id == c.mode_id
            if card.running != running:
                card.running = running
                card.update()
        st = c.status
        if st.connected:
            level, text = "ok", f"{st.device}" + (" · " + tr("{:.0f} images/s", st.fps) if c.power and st.fps else "")
        elif "démo" in st.device:
            level, text = "info", tr("Mode démo : aucun matériel utilisé")
        else:
            level, text = "danger", tr(st.message) if st.message else tr("Contrôleur introuvable")
        if st.locked:
            level, text = "warn", tr("PC verrouillé : LED éteintes")
        self.status_dot.set_level(level)
        self.status_text.setText(text)
        self.mode_note.setText(c.mode_status if c.mode_id == self.sv.state.mode else "")      # déjà traduit par le mode


# ---------------------------------------------------------------------------
# Matériel
# ---------------------------------------------------------------------------
CORNER_LABELS = {"top-left": later("Haut gauche"), "top-right": later("Haut droite"),
                 "bottom-right": later("Bas droite"), "bottom-left": later("Bas gauche")}
SIDE_LABELS = {"top": later("Haut"), "right": later("Droite"), "bottom": later("Bas"), "left": later("Gauche")}
COLOR_ORDERS = ("RGB", "RBG", "GRB", "GBR", "BRG", "BGR")


def list_monitors() -> list[dict]:
    try:
        import mss

        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            return [dict(m) for m in sct.monitors]
    except Exception:
        return []


class HardwarePage(Page):
    def __init__(self, services: Services) -> None:
        super().__init__(services, tr("Matériel"), tr("Décris ta bande LED et ton écran."))
        sv, s = services, services.settings

        # -- nombre de LED --------------------------------------------------
        counts = QWidget()
        cl = QHBoxLayout(counts)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(18)
        self.steppers: dict[str, Stepper] = {}
        for side in SIDES:
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(label(tr(SIDE_LABELS[side]), "small"), 0, Qt.AlignmentFlag.AlignHCenter)
            st = Stepper(s.leds_on(side), 0, 120)
            st.changed.connect(lambda v, sd=side: self._set_count(sd, v))
            col.addWidget(st)
            cl.addLayout(col)
            self.steppers[side] = st
        self.count_row = SettingRow(tr("Nombre de LED"), "", counts)

        self.corner = Segmented([(c, tr(CORNER_LABELS[c])) for c in layout.CORNERS])
        self.corner.changed.connect(lambda c: self._set_start(corner=c))
        self.direction = Segmented([(True, tr("Horaire")), (False, tr("Antihoraire"))])
        self.direction.changed.connect(lambda d: self._set_start(clockwise=d))
        self.order = Combo()
        for o in COLOR_ORDERS:
            self.order.addItem(o, o)
        self.order.currentIndexChanged.connect(lambda _: sv.update_settings(color_order=self.order.currentData()))

        self.detect_btn = button(tr("Détecter et appliquer"), "secondary", self._detect)
        self.device_row = SettingRow(tr("Contrôleur"), "", self.detect_btn)
        self.section(tr("Contrôleur"), top=0)
        self.add_card([self.device_row])

        self.calibrate_btn = button(tr("Lancer la calibration"), "primary", lambda: self.window().open_calibration())
        self.calibrate_row = SettingRow(tr("Calibration guidée"), "", self.calibrate_btn)
        self.section(tr("Calibration"))
        self.add_card([self.calibrate_row])

        self.section(tr("Bande LED"))
        self.add_card([
            self.count_row,
            SettingRow(tr("Point de départ"), tr("Le coin où se trouve la première LED, celle marquée « 1 » sur l'aperçu"),
                       self.corner),
            SettingRow(tr("Sens de la bande"), tr("Dans quel sens la bande fait le tour de l'écran"), self.direction),
            SettingRow(tr("Ordre des couleurs"), tr("Si le rouge s'allume en vert, essaie GRB"), self.order),
        ])

        # -- écran -------------------------------------------------------------
        self.monitor = Combo()
        self.monitors = list_monitors()
        self.monitor.addItem(tr("Écran principal"), "primary")
        for i, m in enumerate(self.monitors[1:], start=1):
            self.monitor.addItem(tr("Écran {} — {}×{}", i, m["width"], m["height"]), i)
        self.monitor.currentIndexChanged.connect(lambda _: sv.update_settings(monitor=self.monitor.currentData()))
        self.fps = ValueSlider(10, 60, s.fps, "{:.0f}")
        self.fps.changed.connect(lambda v: sv.update_settings(fps=round(v)))
        self.section(tr("Écran"))
        self.add_card([
            SettingRow(tr("Écran capturé"), tr("Celui que l'ambilight prolonge sur les bords"), self.monitor),
            SettingRow(tr("Images par seconde"), tr("Plus c'est haut, plus c'est fluide (et plus le processeur travaille)"),
                       self.fps),
        ])

        # -- tests : une couleur fixe reste affichée jusqu'à ce qu'on l'arrête --------
        self._active: str | None = None
        self.test_buttons: dict[str, QPushButton] = {}

        def test_button(key: str, text: str, rgb: tuple | None, kind: str, **options) -> QPushButton:
            btn = button(text, "test")
            btn.setCheckable(True)
            if rgb:
                fg = "#111111" if sum(rgb) > 380 else "#FFFFFF"
                btn.setStyleSheet(f"QPushButton:checked {{ background: #{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}; color: {fg}; }}")
            btn.clicked.connect(lambda _=False, k=key, kd=kind, o=options: self._toggle_test(k, kd, **o))
            self.test_buttons[key] = btn
            return btn

        swatches = QWidget()
        sl = QHBoxLayout(swatches)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        for key, text, rgb in (("red", tr("Rouge"), (255, 0, 0)), ("green", tr("Vert"), (0, 255, 0)),
                               ("blue", tr("Bleu"), (0, 0, 255)), ("white", tr("Blanc"), (255, 255, 255))):
            sl.addWidget(test_button(key, text, rgb, "solid", color=rgb))

        marker = QWidget()
        ml = QHBoxLayout(marker)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(10)
        self.marker_index = Stepper(1, 1, 254)
        self.marker_index.changed.connect(self._marker_moved)
        ml.addWidget(self.marker_index)
        ml.addWidget(test_button("marker", tr("Allumer"), None, "marker", index=1))

        chase = QWidget()
        cl2 = QHBoxLayout(chase)
        cl2.setContentsMargins(0, 0, 0, 0)
        cl2.setSpacing(8)
        cl2.addWidget(test_button("chase", tr("Parcours"), None, "chase"))
        cl2.addWidget(button(tr("Arrêter le test"), "ghost", self._stop_test))

        self.section(tr("Tester"))
        self.add_card([
            SettingRow(tr("Couleur fixe"),
                       tr("Allume toute la bande d'une couleur, jusqu'à ce que tu cliques de nouveau : regarde derrière "
                       "l'écran si toutes les LED sont allumées et de la bonne couleur."), swatches),
            SettingRow(tr("Repérer une LED"),
                       tr("Allume seulement la LED de ce numéro (la LED 1 reste rouge). Monte le numéro : quand plus rien "
                       "ne s'allume, la dernière LED est la précédente."), marker),
            SettingRow(tr("Parcours"), tr("Un point blanc parcourt la bande depuis la LED 1 : vérifie le sens et l'ordre des côtés."),
                       chase),
        ])

        # -- expert --------------------------------------------------------------
        self.transport = Segmented([("auto", tr("Auto")), ("serial", tr("Série")), ("hid", "HID")])
        self.transport.changed.connect(lambda v: sv.update_settings(transport=v))
        self.frame_format = Segmented([("auto", tr("Auto")), ("sync", tr("Groupée")), ("sections", tr("Par sections"))])
        self.frame_format.changed.connect(lambda v: sv.update_settings(frame_format=v))
        self.delay = ValueSlider(0, 20, s.packet_delay * 1000, "{:.0f} ms")
        self.delay.changed.connect(lambda v: sv.update_settings(packet_delay=round(v) / 1000))
        self.only_changes = Toggle(s.send_only_changes)
        self.only_changes.toggledByUser.connect(lambda v: sv.update_settings(send_only_changes=v))
        self.depth = ValueSlider(0.03, 0.30, s.band_depth, "{:.0%}")
        self.depth.changed.connect(lambda v: sv.update_settings(band_depth=round(v, 2)))
        self.step = Stepper(s.pixel_step, 1, 16)
        self.step.changed.connect(lambda v: sv.update_settings(pixel_step=v))
        self.expert_header = label(tr("Réglages avancés"), "section")
        self.body.addSpacing(22)
        self.body.addWidget(self.expert_header)
        self.body.addSpacing(9)
        self.expert_card = self.add_card([
            SettingRow(tr("Liaison USB"), tr("Auto essaie le port série puis le HID"), self.transport),
            SettingRow(tr("Format d'envoi"), tr("Auto : une seule trame par image si le contrôleur la gère (LED synchrones, "
                                         "plus rapide) ; sinon des paquets de sections"), self.frame_format),
            SettingRow(tr("Pause entre les paquets"), tr("Format par sections seulement : monte-la si des LED sautent"),
                       self.delay),
            SettingRow(tr("Envoyer seulement les changements"),
                       tr("Format par sections seulement : beaucoup moins de données en liaison série"), self.only_changes),
            SettingRow(tr("Profondeur des bandes analysées"), tr("Épaisseur de la zone lue sur chaque bord de l'écran"),
                       self.depth),
            SettingRow(tr("Précision de la capture"), tr("Lit 1 pixel sur N : plus N est grand, plus c'est léger"), self.step),
        ])
        self.finish()

        sv.expert_changed.connect(self._sync_expert)
        sv.device_info_changed.connect(self._refresh_device)
        sv.layout_changed.connect(self._refresh_device)
        sv.calibration_changed.connect(self._refresh_calibration)
        sv.mode_changed.connect(lambda _: self._sync_tests())
        sv.power_changed.connect(lambda _: self._sync_tests())
        self._poll = QTimer(self, interval=700)                 # état du contrôleur et du test, tant que la page est visible
        self._poll.timeout.connect(self._tick)
        self._sync_all()
        self._sync_expert(sv.state.expert)
        self._refresh_device()
        self._refresh_calibration()

    # -- calibration -----------------------------------------------------------
    def _refresh_calibration(self) -> None:
        when = self.sv.state.last_calibration
        last = tr("Dernière calibration : {}", time.strftime(tr("%d/%m/%Y à %H:%M"), time.localtime(when))) if when \
            else tr("Pas encore calibrée.")
        self.calibrate_row.desc.setText(
            tr("Des images de test s'affichent en plein écran et les LED les reproduisent : tu règles l'ordre des couleurs, "
               "le sens, le noir, le blanc, les couleurs et la vitesse jusqu'à ce que les LED collent à l'écran, puis une "
               "mesure automatique vérifie tout.") + " " + last)
        self.calibrate_row.desc.setVisible(True)

    # -- contrôleur ----------------------------------------------------------
    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_device()
        self._poll.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._poll.stop()
        if not event.spontaneous():              # on quitte la page : le test s'arrête (réduire la fenêtre ne l'arrête pas)
            self._stop_test()

    def _tick(self) -> None:
        self._refresh_device()
        self._sync_tests()

    def _refresh_device(self) -> None:
        c, s = self.sv.controller, self.sv.settings
        if c.info is not None:
            text = c.info.summary + "."
            if c.info.lamps != s.total_leds:
                text += " " + tr("La bande est réglée sur {} LED : clique sur « Détecter et appliquer » pour reprendre "
                                 "le bon nombre.", s.total_leds)
            else:
                text += " " + tr("La bande est réglée sur ce nombre.")
        elif c.status.connected:
            text = tr("Contrôleur connecté, mais il n'a pas donné son nombre de LED : règle-le à la main ci-dessous.")
        elif "démo" in c.status.device:
            text = tr("Mode démo : aucun contrôleur n'est utilisé.")
        else:
            text = (tr(c.status.message) if c.status.message else tr("Contrôleur non connecté.")) + " " + \
                tr("Ferme DX Light puis clique sur « Détecter ».")
        self.device_row.desc.setText(text)
        self.device_row.desc.setVisible(True)

    def _detect(self) -> None:
        sv = self.sv
        if sv.controller.info is None:               # pas encore de réponse : on rouvre la liaison puis on relit
            sv.controller.apply_hardware(reconnect=True)
            sv.notice.emit(tr("Je relis le contrôleur…"))
            QTimer.singleShot(2500, lambda: sv.detect_hardware())
        else:
            sv.detect_hardware()
        self._sync_all()

    # -- tests -----------------------------------------------------------------
    def _toggle_test(self, key: str, kind: str, **options) -> None:
        c = self.sv.controller
        if self._active == key and c.testing:
            c.stop_test()
            self._active = None
        else:
            if key == "marker":
                options["index"] = self.marker_index.value()
            c.run_test(kind, **options)
            self._active = key
        self._sync_tests()

    def _marker_moved(self, value: int) -> None:
        if self._active == "marker" and self.sv.controller.testing:
            self.sv.controller.run_test("marker", index=value)

    def _stop_test(self) -> None:
        self.sv.controller.stop_test()
        self._active = None
        self._sync_tests()

    def _sync_tests(self) -> None:
        if not self.sv.controller.testing:
            self._active = None
        for key, btn in self.test_buttons.items():
            btn.setChecked(key == self._active)

    def _sync_expert(self, on: bool) -> None:
        self.expert_header.setVisible(on)
        self.expert_card.setVisible(on)

    def _sync_all(self) -> None:
        s = self.sv.settings
        for side, st in self.steppers.items():
            st.set_value(s.leds_on(side))
        self.count_row.desc.setText(tr("Total : {} LED", s.total_leds))
        self.count_row.desc.setVisible(True)
        start = layout.describe_start(s)
        self.corner.set_value(start[0] if start else None)
        self.direction.set_value(start[1] if start else None)
        self.order.blockSignals(True)
        self.order.setCurrentIndex(max(0, self.order.findData(s.color_order)))
        self.order.blockSignals(False)
        self.monitor.blockSignals(True)
        self.monitor.setCurrentIndex(max(0, self.monitor.findData(s.monitor)))
        self.monitor.blockSignals(False)
        self.transport.set_value(s.transport)
        self.frame_format.set_value(s.frame_format)
        self._refresh_device()

    def _set_count(self, side: str, value: int) -> None:
        self.sv.update_settings(**{f"leds_{side}": value})
        self._sync_all()                                   # si la valeur a été refusée, l'affichage revient en arrière

    def _set_start(self, corner: str | None = None, clockwise: bool | None = None) -> None:
        current = layout.describe_start(self.sv.settings) or ("top-left", True)   # ordre personnalisé : on repart de zéro
        order, reverse = layout.strip_from_start(corner or current[0], current[1] if clockwise is None else clockwise)
        self.sv.update_settings(side_order=order, reverse_strip=reverse)
        self._sync_all()


# ---------------------------------------------------------------------------
# Système
# ---------------------------------------------------------------------------
class SystemPage(Page):
    def __init__(self, services: Services) -> None:
        super().__init__(services, tr("Système"), tr("Démarrage, économie d'énergie et apparence."))
        sv, st = services, services.state

        self.login = Toggle(system.launch_at_login_status() != "off")
        self.login.toggledByUser.connect(self._set_login)
        self.auto_power = self._toggle(st.auto_power, "auto_power")
        self.tray = self._toggle(st.close_to_tray, "close_to_tray")
        self.section(tr("Démarrage"), top=0)
        self.add_card([
            SettingRow(tr("Lancer avec Windows"), tr("Démarre en arrière-plan à l'ouverture de ta session, sans fenêtre"),
                       self.login),
            SettingRow(tr("Allumer les LED au lancement"), tr("Reprend le dernier mode utilisé"), self.auto_power),
            SettingRow(tr("Fermer = réduire dans la zone de notification"),
                       tr("Le bouton ✕ garde le programme actif près de l'horloge. Pour quitter : clic droit sur l'icône"),
                       self.tray),
        ])

        self.off_exit = self._toggle(st.off_on_exit, "off_on_exit")
        self.off_lock = self._toggle(st.off_on_lock, "off_on_lock")
        self.off_lock.toggledByUser.connect(lambda v: setattr(sv.controller, "off_on_lock", v))
        self.section(tr("Économie"))
        self.add_card([
            SettingRow(tr("Éteindre en quittant"), tr("Les LED s'éteignent quand le programme se ferme"), self.off_exit),
            SettingRow(tr("Éteindre quand le PC est verrouillé"),
                       tr("Et les rallume au déverrouillage. Évite de capturer l'écran de verrouillage"), self.off_lock),
        ])

        self.hotkeys = self._toggle(st.hotkeys, "hotkeys")
        self.hotkeys.toggledByUser.connect(lambda _: sv.hotkeys_changed.emit())
        self.section(tr("Raccourcis"))
        self.add_card([
            SettingRow(tr("Raccourcis globaux"),
                       tr("Ctrl + Alt + L allume ou éteint · M change de mode · ↑ ↓ règlent la luminosité, "
                       "même quand le programme est caché"), self.hotkeys),
        ])

        self.check_updates = self._toggle(st.check_updates, "check_updates")
        self.section(tr("Mises à jour"))
        self.add_card([
            SettingRow(tr("Chercher les nouvelles versions"), tr("Une seule requête anonyme à GitHub, au plus toutes les 4 h. "
                       "Rien ne s'installe sans ton clic"), self.check_updates),
            SettingRow(tr("Version {}", paths.VERSION), tr("Mettre à jour, ou revenir à une version précédente"),
                       button(tr("Voir les versions"), "secondary", lambda: self.window().open_versions())),
        ])

        self.theme = Segmented([("vice", tr("Vice City")), ("system", tr("Système")), ("light", tr("Clair")), ("dark", tr("Sombre"))])
        self.theme.set_value(st.theme)
        self.theme.changed.connect(self._set_theme)
        self.language = Combo()
        self.language.addItem(tr("Système"), "auto")
        for code, name in i18n.LANGUAGES:
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(st.language)))
        self.language.currentIndexChanged.connect(lambda _: self._set_language(self.language.currentData()))
        self.section(tr("Apparence"))
        self.add_card([
            SettingRow(tr("Thème"), tr("Couleurs de toute l'app. Vice City : le bleu et le rose du logo GTA VI. "
                                       "Système suit le mode clair/sombre de Windows. S'applique tout de suite."), self.theme),
            SettingRow(tr("Langue"), tr("Langue des menus et des messages. Système suit la langue d'affichage de Windows. "
                                        "S'applique au prochain démarrage de l'app."), self.language),
        ])
        self.finish()
        self.timer = QTimer(self, interval=2000)       # l'inscription au démarrage peut changer en dehors du programme
        self.timer.timeout.connect(self._poll_login)
        self.timer.start()

    def _toggle(self, value: bool, attr: str) -> Toggle:
        t = Toggle(value)
        t.toggledByUser.connect(lambda v, a=attr: self._set_state(a, v))
        return t

    def _set_state(self, attr: str, value: bool) -> None:
        setattr(self.sv.state, attr, value)
        self.sv.touch_state()

    def _set_login(self, on: bool) -> None:
        try:
            system.set_launch_at_login(on)
        except OSError as exc:
            self.sv.notice.emit(tr("Impossible de modifier le démarrage : {}", exc))
            self.login.set_checked_silently(not on)
            return
        self.sv.saved.emit()

    def _poll_login(self) -> None:
        if self.isVisible():
            self.login.set_checked_silently(system.launch_at_login_status() != "off")

    def _set_language(self, value: str) -> None:
        if value == self.sv.state.language:
            return
        self.sv.state.language = value
        self.sv.touch_state()
        if i18n.resolve(value, i18n.system_culture()) == i18n.current:     # déjà la langue affichée
            return
        self.sv.flush()
        box = QMessageBox(QMessageBox.Icon.Question, tr("Langue"),
                          tr("La nouvelle langue s'affichera au redémarrage de l'app. Redémarrer maintenant ?"),
                          parent=self.window())
        now = box.addButton(tr("Redémarrer maintenant"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Plus tard"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(now)
        box.exec()
        if box.clickedButton() is now:
            self.sv.restart_requested.emit()
        else:
            self.sv.notice.emit(tr("Langue enregistrée : elle s'appliquera au prochain démarrage de l'app."))

    def _set_theme(self, value: str) -> None:
        self.sv.state.theme = value
        self.sv.touch_state()
        self.sv.theme_changed.emit()


# ---------------------------------------------------------------------------
# Vérifications
# ---------------------------------------------------------------------------
class ChecksPage(Page):
    def __init__(self, services: Services, hotkeys_registered) -> None:
        super().__init__(services, tr("Vérifications"), tr("L'état de ce dont le programme a besoin pour fonctionner."))
        self.hotkeys_registered = hotkeys_registered
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(tr("Revérifier"), "secondary", self.refresh))
        self.body.addLayout(bar)
        self.body.addSpacing(10)
        self.card = Card()
        self.body.addWidget(self.card)
        self.finish()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        sv = self.sv
        checks = run_checks(sv.settings, sv.controller.status, sv.state.hotkeys, self.hotkeys_registered(),
                            list_monitors(), info=sv.controller.info)
        clear_layout(self.card.vbox)
        for i, check in enumerate(checks):
            self.card.vbox.addWidget(self._row(check, i == len(checks) - 1))

    def _row(self, check: Check, last: bool) -> QWidget:
        control = QWidget()
        cl = QHBoxLayout(control)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)
        if check.action:
            cl.addWidget(button(check.action_label, "secondary", lambda c=check: self._act(c)))
        cl.addWidget(StatusDot(check.level))               # le voyant reste calé à droite, aligné d'une ligne à l'autre
        row = SettingRow(check.title, check.detail, control, last)
        return row

    def _act(self, check: Check) -> None:
        sv = self.sv
        if check.action == "close_dx":
            for pid, _ in system.find_dx_light():
                system.close_process(pid)
            sv.controller.apply_hardware()          # reprend la liaison tout de suite
        elif check.action == "detect":
            sv.detect_hardware()
        elif check.action in ("fix_startup", "enable_startup"):
            system.set_launch_at_login(True)
        elif check.action == "open_data":
            system.open_folder(paths.data_dir())
        QTimer.singleShot(600, self.refresh)


# ---------------------------------------------------------------------------
# À propos
# ---------------------------------------------------------------------------
class AboutPage(Page):
    def __init__(self, services: Services) -> None:
        super().__init__(services, tr("À propos"), f"{paths.APP_TITLE} {paths.VERSION}")
        info = QWidget()
        il = QVBoxLayout(info)
        il.setContentsMargins(0, 0, 0, 0)
        il.addWidget(button(tr("Ouvrir le dossier"), "secondary", lambda: system.open_folder(paths.data_dir())),
                     0, Qt.AlignmentFlag.AlignRight)
        self.add_card([
            SettingRow(tr("Remplace DX Light"), tr("Pilote directement le contrôleur Robobloq (USB, série ou HID), sans "
                                            "DX Light. Ferme DX Light avant de lancer ce programme.")),
            SettingRow(tr("Dossier de données"),
                       f"{paths.data_dir()}\n" + tr("Réglages (app.json, config.json) et journal (log.txt)"),
                       info),
            SettingRow(tr("Confidentialité"), tr("Aucune télémétrie. Le seul accès au réseau est la recherche de nouvelles "
                                          "versions sur GitHub (désactivable dans Système). La capture de l'écran et de "
                                          "l'audio ne sort jamais du PC : seules des couleurs sont envoyées aux LED.")),
        ])
        self.finish()
