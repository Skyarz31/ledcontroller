"""Contrôleur : un thread qui fait tourner le mode actif et envoie les images aux LED.

Il gère aussi la luminosité générale, l'allumage/extinction en fondu, la
reconnexion du contrôleur USB, la pause quand le PC est verrouillé et les tests.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np

from . import system
from .colors import reorder_channels
from .config import Settings
from .driver import LedDriver
from .hardware import ControllerInfo, read_controller_info
from .modes import DEFAULT_MODE, MODE_BY_ID, Mode, ModeContext
from .transport import NullTransport, Transport, TransportError, open_transport
from .i18n import later, tr

log = logging.getLogger(__name__)

FADE_SECONDS = 0.35
RECONNECT_EVERY = 2.0
RETRY_MODE_EVERY = 1.5
LOCK_CHECK_EVERY = 1.0
OPEN_TIMEOUT = 5.0          # au-delà, on considère que Windows / le contrôleur est bloqué
SEND_STALL = 3.0            # une image qui n'a pas fini d'être écrite au bout de ce temps : liaison bloquée
HUNG_MESSAGE = (later("Le contrôleur USB ne répond plus (Windows n'arrive plus à lui parler). "
                "Quitte l'application, puis débranche et rebranche son câble USB."))
NO_DEVICE_ENV = "LEDCONTROLLER_NO_DEVICE"   # =1 : ne touche à aucun matériel (démo, tests)


@dataclass
class Status:
    connected: bool = False
    device: str = ""
    message: str = ""        # problème à afficher : contrôleur absent, mode en erreur...
    fps: float = 0.0
    locked: bool = False


class TestPattern:
    """Image de test (couleurs brutes), qui reste affichée jusqu'à ce qu'on l'arrête.

    "solid"  : toutes les LED d'une couleur fixe (comme un interrupteur, le temps de regarder derrière l'écran) ;
    "marker" : une seule LED allumée en blanc (la numéro `index`), la LED 1 restant rouge : sert à compter ;
    "chase"  : un point blanc qui parcourt la bande en boucle ;
    "range"  : `count` LED de la couleur donnée, à partir de la numéro `index` (un côté de l'écran, pour la calibration).
    """

    KINDS = ("solid", "marker", "chase", "range")
    PER_LED = 0.12

    def __init__(self, kind: str, n: int, color: tuple = (255, 255, 255), index: int = 1, count: int = 1) -> None:
        if kind not in self.KINDS:
            raise ValueError(f"test inconnu : {kind}")
        self.kind, self.n = kind, max(1, n)
        self.color = tuple(int(c) for c in color)
        self.index = index
        self.count = max(1, count)
        self.t = 0.0

    def render(self, dt: float) -> np.ndarray:
        self.t += dt
        frame = np.zeros((self.n, 3), dtype=np.uint8)
        if self.kind == "solid":
            frame[:] = self.color
        elif self.kind == "range":
            start = min(max(self.index, 1), self.n) - 1
            frame[start:start + self.count] = self.color
        elif self.kind == "marker":
            frame[0] = (255, 0, 0)
            frame[min(max(self.index, 1), self.n) - 1] = (255, 255, 255) if self.index > 1 else (255, 0, 0)
        else:
            head = int(self.t // self.PER_LED) % self.n
            frame[head] = (255, 255, 255)
            frame[0] = (255, 0, 0) if head else frame[0]        # la LED 1 reste rouge : repère du départ
        return frame


class FrameSender:
    """Envoie les images dans un thread à part : la capture de l'image suivante continue pendant ce temps,
    et si l'envoi prend du retard seule la plus récente est envoyée (jamais de file d'attente qui s'allonge)."""

    def __init__(self, send: Callable[[np.ndarray], object]) -> None:
        self._send = send
        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._wake = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._stopping = False
        self._started = 0.0                     # début de l'écriture en cours (0 : rien en cours)
        self.error: Exception | None = None
        self._thread = threading.Thread(target=self._run, name="leds-send", daemon=True)
        self._thread.start()

    def submit(self, frame: np.ndarray) -> None:
        with self._lock:
            self._frame = frame
            self._idle.clear()
        self._wake.set()

    def wait_idle(self, timeout: float = 0.5) -> None:
        self._idle.wait(timeout)

    def busy_for(self) -> float:
        """Depuis combien de secondes l'écriture en cours dure (0 si aucune)."""
        started = self._started
        return time.monotonic() - started if started else 0.0

    def close(self) -> None:
        self._stopping = True
        self._wake.set()
        self._thread.join(timeout=2)

    def _run(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            if self._stopping:
                self._idle.set()
                return
            with self._lock:
                frame, self._frame = self._frame, None
            if frame is not None:
                self._started = time.monotonic()
                try:
                    self._send(frame)
                except Exception as exc:        # remonté au contrôleur, qui coupe et rouvre la liaison
                    self.error = exc
                    self._idle.set()
                    return
                finally:
                    self._started = 0.0
            with self._lock:
                if self._frame is None:
                    self._idle.set()


class Controller:
    def __init__(
        self,
        settings: Settings,
        params: dict,
        mode: str = DEFAULT_MODE,
        brightness: float = 1.0,
        off_on_lock: bool = True,
        open_fn: Callable[[Settings], Transport] = open_transport,
        lock_fn: Callable[[], bool] = system.is_session_locked,
        threaded_send: bool = False,
        on_info: Callable[[ControllerInfo], None] | None = None,
    ) -> None:
        self.settings = settings
        self.params = params                    # {id du mode: réglages vivants}
        self.mode_id = mode
        self.brightness = brightness
        self.off_on_lock = off_on_lock
        self.power = False
        self.status = Status()
        self.last_frame: np.ndarray | None = None   # ce qui est envoyé aux LED (RGB logique), pour l'aperçu
        self.mode_status = ""
        self.mode_alert = ""                          # message à notifier une fois (ex. vidéo protégée)
        self.info: ControllerInfo | None = None       # ce que le contrôleur dit de lui (nombre de LED...)
        self.on_info = on_info

        self._threaded_send = threaded_send
        self._sender: FrameSender | None = None
        self._resume = False
        self._open_fn = open_fn
        self._lock_fn = lock_fn
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._off_on_stop = True
        self._reload = False                    # relire les réglages : on rouvre le mode (capture...)
        self._reconnect = False                 # ...et, si besoin, la liaison USB
        self._test: TestPattern | None = None

        self._transport: Transport | None = None
        self._driver: LedDriver | None = None
        self._opening: tuple[threading.Thread, dict, float] | None = None    # ouverture USB en cours (thread, résultat, début)
        self._next_connect = 0.0
        self._mode: Mode | None = None
        self._mode_key: str | None = None
        self._mode_retry_at = 0.0
        self._level = 0.0
        self._blank_sent = False
        self._locked = False
        self._next_lock_check = 0.0
        self._fps = 0.0
        self._now = 0.0

    # -- commandes (appelées depuis l'interface) -----------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="leds", daemon=True)
        self._thread.start()

    def shutdown(self, turn_off: bool = True) -> None:
        self._off_on_stop = turn_off
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def set_power(self, on: bool) -> None:
        self.power = on

    def set_mode(self, mode_id: str) -> None:
        if mode_id in MODE_BY_ID:
            self.mode_id = mode_id

    def apply_hardware(self, reconnect: bool = True) -> None:
        """À appeler après un changement du nombre de LED, de l'écran, du transport...

        `reconnect=False` : seul le mode est rouvert (nombre de LED, écran...), la liaison USB reste en place :
        pas de coupure ni de nouvelle interrogation du contrôleur à chaque clic.
        """
        self._reconnect = self._reconnect or reconnect
        self._reload = True

    @property
    def lamps(self) -> int:
        """Nombre de LED annoncé par le contrôleur (0 tant qu'on ne le sait pas)."""
        return self.info.lamps if self.info else 0

    def run_test(self, kind: str, color: tuple = (255, 255, 255), index: int = 1, count: int = 1) -> None:
        """Lance (ou change) un test, qui reste affiché jusqu'à stop_test()."""
        n = max(self.settings.total_leds, self.lamps)        # toutes les LED du contrôleur, même celles hors réglage
        self._test = TestPattern(kind, n, color, index, count)

    def stop_test(self) -> None:
        if self._test is not None:
            self._test = None
            self._resume = True

    @property
    def test(self) -> TestPattern | None:
        return self._test

    @property
    def testing(self) -> bool:
        return self._test is not None

    # -- thread --------------------------------------------------------------
    def _run(self) -> None:
        last = time.monotonic()
        try:
            while not self._stop.is_set():
                started = time.monotonic()
                dt = min(started - last, 0.25)
                last = started
                try:
                    self._tick(started, dt)
                except Exception:
                    log.exception("erreur dans la boucle des LED")
                    self._drop_transport(later("erreur d'envoi"))
                if dt > 0:
                    self._fps = 0.9 * self._fps + 0.1 / dt if self._fps else 1.0 / dt
                self.status.fps = self._fps if self._active() else 0.0
                period = 1.0 / self.settings.fps if self._active() else 0.1
                remaining = period - (time.monotonic() - started)
                if remaining > 0:
                    time.sleep(remaining)
        finally:
            self._close_mode()
            self._close_sender()
            if self._driver is not None and self._off_on_stop:
                try:
                    self._driver.off()
                except Exception:
                    pass
            if self._transport is not None:
                self._transport.close()

    def _active(self) -> bool:
        return self._level > 0 or self._test is not None or (self.power and not self._locked)

    def _tick(self, now: float, dt: float) -> None:
        self._now = now
        if self._reload:
            self._reload = False
            self._close_mode()
            if self._reconnect:
                self._reconnect = False
                self._drop_transport("")
        if now >= self._next_lock_check:
            self._next_lock_check = now + LOCK_CHECK_EVERY
            self._locked = self.off_on_lock and self._lock_fn()
            self.status.locked = self._locked

        # Test : prend la main sur tout, même LED éteintes
        if self._test is not None:
            connected = self._ensure_transport(now)
            self._test.n = max(self.settings.total_leds, self.lamps)       # suit les réglages en direct
            frame = self._test.render(dt)
            self.last_frame = frame[:self.settings.total_leds]
            if connected:
                self._send(frame)
            return
        if self._resume:
            self._resume = False
            self._blank_sent = False
            self._level = 0.0
            if self._driver is not None:
                self._wait_sender()
                self._driver.invalidate()

        target = 1.0 if (self.power and not self._locked) else 0.0
        step = dt / FADE_SECONDS
        self._level = min(target, self._level + step) if target > self._level else max(target, self._level - step)

        if self._level <= 0.0 and target == 0.0:        # éteint : on libère l'écran / le micro
            self._close_mode()
            self.last_frame = None
            if not self._blank_sent and self._ensure_transport(now):
                self._wait_sender()
                self._driver.off()
                self._blank_sent = True
            return
        self._blank_sent = False

        connected = self._ensure_transport(now)
        mode = self._ensure_mode(now)
        if mode is None:
            return
        try:
            frame = np.asarray(mode.render(dt), dtype=np.float32)
        except Exception as exc:   # ex. capture impossible pendant un écran sécurisé : on réessaie plus tard
            log.warning("mode %s : %s", mode.id, exc)
            self.status.message = f"{tr(mode.title)} : {exc}"
            self._close_mode()
            self._mode_retry_at = now + RETRY_MODE_EVERY
            return
        self.mode_status = mode.status
        self.mode_alert = mode.alert
        out = np.clip(np.rint(frame * (self._level * self.brightness)), 0, 255).astype(np.uint8)
        self.last_frame = out
        if connected:
            self._send(out)

    # -- transport -------------------------------------------------------------
    def _ensure_transport(self, now: float) -> bool:
        if self._transport is not None:
            return True
        if now < self._next_connect:
            return False
        self._next_connect = now + RECONNECT_EVERY
        if os.environ.get(NO_DEVICE_ENV):
            self.status.connected, self.status.device = False, "mode démo (aucun matériel)"
            self.status.message = ""
            return False
        try:
            transport = self._open_guarded(now)
        except TransportError as exc:
            self.status.connected, self.status.device, self.status.message = False, "", str(exc)
            return False
        if transport is None:
            return False
        self._transport = transport
        s = self.settings
        self._driver = LedDriver(self._transport, s.packet_delay, s.send_only_changes, s.keepalive)
        self._read_info()
        self.status.connected, self.status.device, self.status.message = True, self._transport.description, ""
        if self.info is not None:
            self.status.device += f" · {self.info.lamps} LED"
        if self._threaded_send:
            self._sender = FrameSender(self._driver.send)
        return True

    def _open_guarded(self, now: float) -> Transport | None:
        """Ouvre la liaison dans un thread à part : si Windows ou le contrôleur est bloqué, l'ouverture ne rend
        jamais la main. On le dit à l'écran au lieu de figer les LED sans explication."""
        if self._opening is None:
            box: dict = {}

            def work() -> None:
                try:
                    box["transport"] = self._open_fn(self.settings)
                except BaseException as exc:         # noqa: BLE001 - transmis à l'appelant
                    box["error"] = exc

            thread = threading.Thread(target=work, name="leds-open", daemon=True)
            self._opening = (thread, box, time.monotonic())
            thread.start()
        thread, box, began = self._opening
        thread.join(0.3 if time.monotonic() - began < 0.3 else 0.0)
        if thread.is_alive():
            if time.monotonic() - began > OPEN_TIMEOUT and self.status.message != HUNG_MESSAGE:
                log.warning("ouverture de la liaison USB bloquée depuis %.0f s", time.monotonic() - began)
                self.status.connected, self.status.device, self.status.message = False, "", HUNG_MESSAGE
            self._next_connect = now          # on re-regarde à la prochaine image
            return None
        self._opening = None
        if "error" in box:
            error = box["error"]
            if isinstance(error, TransportError):
                raise error
            raise TransportError(str(error))
        return box["transport"]

    def _read_info(self) -> None:
        """Demande son nombre de LED au contrôleur (lecture seule, comme DX Light à chaque connexion)."""
        info = read_controller_info(self._transport, self._driver.ids.next())
        self.info = info
        fmt = self.settings.frame_format
        self._driver.sync_frames = fmt == "sync" or (fmt == "auto" and info is not None and info.sync_frames)
        self._driver.lamps = info.lamps if info else 0
        self._driver.tolerance = 3          # des LED voisines à ±3/255 partagent une section : trame plus courte, même image
        if info is None:
            log.info("le contrôleur n'a pas répondu à la demande d'informations")
        else:
            log.info("contrôleur : %s (trame %s)", info.summary, "groupée" if self._driver.sync_frames else "par sections")
            if self.on_info is not None:
                try:
                    self.on_info(info)
                except Exception:
                    log.exception("rappel on_info")

    def _close_sender(self) -> None:
        sender, self._sender = self._sender, None
        if sender is not None:
            sender.close()

    def _wait_sender(self) -> None:
        if self._sender is not None:
            self._sender.wait_idle()

    def _drop_transport(self, message: str) -> None:
        self._close_sender()
        transport, self._transport = self._transport, None
        if transport is not None:
            def close() -> None:
                try:
                    transport.close()
                except Exception:
                    pass
            closer = threading.Thread(target=close, name="leds-close", daemon=True)   # peut bloquer si l'USB est coincé
            closer.start()
            closer.join(0.5)
        self._driver = None
        self.status.connected = False
        if message:
            self.status.message = message
        self._next_connect = self._now + RECONNECT_EVERY if message else 0.0

    def _send(self, rgb: np.ndarray) -> None:
        try:
            frame = reorder_channels(rgb, self.settings.color_order)
            if self._sender is not None:
                if self._sender.error is not None:
                    raise self._sender.error
                if self._sender.busy_for() > SEND_STALL:
                    raise TransportError(HUNG_MESSAGE)
                self._sender.submit(frame)
            else:
                self._driver.send(frame)
        except Exception as exc:
            log.warning("envoi impossible : %s", exc)
            self._drop_transport(HUNG_MESSAGE if isinstance(exc, TransportError) else later("liaison perdue, reconnexion…"))

    # -- mode ------------------------------------------------------------------
    def _ensure_mode(self, now: float) -> Mode | None:
        if self._mode is not None and self._mode_key == self.mode_id:
            return self._mode
        self._close_mode()
        if now < self._mode_retry_at:
            return None
        cls = MODE_BY_ID[self.mode_id]
        mode = cls(ModeContext(self.settings, self.params[cls.id]))
        try:
            mode.open()
        except Exception as exc:
            log.exception("ouverture du mode %s impossible", cls.id)
            self.status.message = f"{tr(cls.title)} : {exc}"
            self._mode_retry_at = now + RETRY_MODE_EVERY
            try:
                mode.close()
            except Exception:
                pass
            return None
        self._mode, self._mode_key = mode, cls.id
        if self.status.message.startswith(tr(cls.title)):
            self.status.message = ""
        return mode

    def _close_mode(self) -> None:
        mode, self._mode, self._mode_key = self._mode, None, None
        if mode is not None:
            try:
                mode.close()
            except Exception:
                log.exception("fermeture du mode")
