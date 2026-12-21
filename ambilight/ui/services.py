"""Lien entre l'interface et le reste : réglages, état, contrôleur, enregistrement automatique."""
from __future__ import annotations

import logging
from dataclasses import fields, replace
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from .. import hardware, paths
from ..appstate import AppState
from ..config import Settings
from ..controller import Controller
from ..modes import MODE_BY_ID, MODES
from .versions import UpdateWatcher
from ..i18n import tr

log = logging.getLogger(__name__)

# Changent ce que lit le mode (nombre de LED, écran, bandes) : on rouvre le mode, la liaison USB reste en place.
MODE_FIELDS = {"leds_top", "leds_right", "leds_bottom", "leds_left", "side_order", "reverse_strip",
               "color_order", "monitor", "band_depth", "pixel_step"}
# Changent la liaison avec le contrôleur : on la rouvre.
LINK_FIELDS = {"transport", "serial_port", "baudrate", "packet_delay", "send_only_changes", "frame_format"}
HARDWARE_FIELDS = MODE_FIELDS | LINK_FIELDS


class Services(QObject):
    saved = Signal()                  # un réglage vient d'être enregistré
    power_changed = Signal(bool)
    mode_changed = Signal(str)
    brightness_changed = Signal(float)
    expert_changed = Signal(bool)
    theme_changed = Signal()
    hotkeys_changed = Signal()
    layout_changed = Signal()         # nombre de LED, sens de la bande...
    notice = Signal(str)              # message court à afficher
    restart_requested = Signal()      # l'utilisateur veut redémarrer l'app (pour appliquer la langue)
    info_arrived = Signal(object)     # le contrôleur a répondu (appelé depuis le thread des LED)
    device_info_changed = Signal()    # nombre de LED, version... à rafraîchir à l'écran
    calibration_changed = Signal()    # une calibration vient de se terminer (gardée ou annulée)

    def __init__(self, settings: Settings, state: AppState, controller: Controller,
                 config_path: str | Path | None = None) -> None:
        super().__init__()
        self.settings = settings
        self.state = state
        self.controller = controller
        self.config_path = config_path
        self._state_timer = QTimer(self, singleShot=True, interval=400)
        self._state_timer.timeout.connect(self._write_state)
        self._config_timer = QTimer(self, singleShot=True, interval=400)
        self._config_timer.timeout.connect(self._write_config)
        self.updates = UpdateWatcher(self)         # nouvelle version disponible ? (au plus toutes les 12 h)
        self.info_arrived.connect(self._on_info)
        controller.on_info = self.info_arrived.emit

    # -- enregistrement ----------------------------------------------------
    def touch_state(self) -> None:
        """Un réglage a changé : enregistre dans un instant (évite d'écrire à chaque cran d'un curseur)."""
        self._state_timer.start()

    def _write_state(self) -> None:
        try:
            self.state.save()
            self.saved.emit()
        except OSError as exc:
            log.error("enregistrement impossible : %s", exc)
            self.notice.emit(tr("Enregistrement impossible : {}", exc))

    def _write_config(self) -> None:
        try:
            self.settings.save(self.config_path)
            self.saved.emit()
        except OSError as exc:
            log.error("enregistrement du matériel impossible : %s", exc)
            self.notice.emit(tr("Enregistrement impossible : {}", exc))

    def flush(self) -> None:
        for timer, write in ((self._state_timer, self._write_state), (self._config_timer, self._write_config)):
            if timer.isActive():
                timer.stop()
                write()

    # -- actions ------------------------------------------------------------
    def set_power(self, on: bool) -> None:
        if on:
            self.controller.stop_test()
        self.controller.set_power(on)
        self.power_changed.emit(on)

    def toggle_power(self) -> None:
        self.set_power(not self.controller.power)

    def select_mode(self, mode_id: str, power_on: bool = True) -> None:
        if mode_id not in MODE_BY_ID:
            return
        self.state.mode = mode_id
        self.controller.stop_test()
        self.controller.set_mode(mode_id)
        self.touch_state()
        self.mode_changed.emit(mode_id)
        if power_on and not self.controller.power:
            self.set_power(True)

    def next_mode(self) -> None:
        ids = [m.id for m in MODES]
        self.select_mode(ids[(ids.index(self.state.mode) + 1) % len(ids)])

    def set_brightness(self, value: float) -> None:
        value = min(max(value, 0.0), 1.0)
        self.state.brightness = value
        self.controller.brightness = value
        self.touch_state()
        self.brightness_changed.emit(value)

    def set_expert(self, on: bool) -> None:
        self.state.expert = on
        self.touch_state()
        self.expert_changed.emit(on)

    def update_settings(self, **changes) -> bool:
        """Modifie le matériel. Refuse (False) une valeur invalide, sans rien changer."""
        try:
            new = replace(self.settings, **changes).validate()
        except (ValueError, TypeError) as exc:
            self.notice.emit(str(exc))
            return False
        for f in fields(Settings):
            setattr(self.settings, f.name, getattr(new, f.name))   # même objet : les modes le gardent en référence
        self._config_timer.start()
        if HARDWARE_FIELDS & set(changes):
            self.controller.apply_hardware(reconnect=bool(LINK_FIELDS & set(changes)))
        self.layout_changed.emit()
        return True

    # -- contrôleur -----------------------------------------------------------
    def primary_aspect(self) -> float:
        """Proportions (largeur / hauteur) de l'écran capturé, 16/9 si on ne sait pas."""
        try:
            import mss

            with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                monitors = sct.monitors
                wanted = self.settings.monitor
                if wanted == "primary":
                    mon = next((m for m in monitors[1:] if m.get("is_primary")), monitors[1])
                else:
                    mon = monitors[wanted]
                return mon["width"] / mon["height"]
        except Exception:
            return hardware.DEFAULT_ASPECT

    def detect_hardware(self, automatic: bool = False) -> bool:
        """Règle la bande d'après le contrôleur (nombre de LED) et les réglages de DX Light (côtés, sens, couleurs)."""
        suggestion = hardware.suggest_settings(self.controller.info, hardware.dx_light_profile(), self.primary_aspect())
        if suggestion is None:
            if not automatic:
                self.notice.emit(tr("Le contrôleur n'a pas répondu : ferme DX Light, vérifie le câble USB, puis réessaie."))
            return False
        if not self.update_settings(**suggestion):
            return False
        self.state.hardware_detected = True
        self.touch_state()
        names = (("top", "haut"), ("left", "gauche"), ("right", "droite"), ("bottom", "bas"))
        sides = ", ".join(f"{name} {suggestion['leds_' + side]}" for side, name in names if suggestion["leds_" + side])
        total = sum(suggestion[f"leds_{side}"] for side in ("top", "right", "bottom", "left"))
        self.notice.emit(tr("{} LED réglées : {}.", total, sides))
        return True

    def _on_info(self, info) -> None:
        self.device_info_changed.emit()
        if not self.state.hardware_detected:
            self.detect_hardware(automatic=True)           # premier lancement : la bande est réglée toute seule
