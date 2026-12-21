"""Démarrage de l'application : instance unique, thème, contrôleur, fenêtre, zone de notification, raccourcis."""
from __future__ import annotations

import logging
import os
import sys
from ctypes import wintypes
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QAbstractNativeEventFilter, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .. import i18n, paths, system, updater
from ..appstate import AppState
from ..config import Settings
from ..controller import Controller
from ..modes import MODES
from . import theme
from .appicon import make_icon
from .services import Services
from .versions import show_whats_new_if_needed
from .window import MainWindow
from ..i18n import tr

log = logging.getLogger("ambilight")
SERVER_NAME = f"{paths.APP_NAME}-instance{os.environ.get('LEDCONTROLLER_INSTANCE', '')}"

HOTKEYS = {  # id : (modificateurs, touche virtuelle)
    1: (system.MOD_CONTROL | system.MOD_ALT, 0x4C),   # L : allumer / éteindre
    2: (system.MOD_CONTROL | system.MOD_ALT, 0x4D),   # M : mode suivant
    3: (system.MOD_CONTROL | system.MOD_ALT, 0x26),   # flèche haut : plus lumineux
    4: (system.MOD_CONTROL | system.MOD_ALT, 0x28),   # flèche bas : moins lumineux
}


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, handler) -> None:
        super().__init__()
        self.handler = handler

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == system.WM_HOTKEY:
                self.handler(int(msg.wParam))
        return False, 0


def setup_logging() -> None:
    handler = RotatingFileHandler(paths.log_file(), maxBytes=300_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)

    def hook(kind, value, trace):
        logging.getLogger("ambilight").critical("exception non gérée", exc_info=(kind, value, trace))
    sys.excepthook = hook


def load_settings(config) -> Settings:
    try:
        return Settings.load(config)
    except (ValueError, OSError) as exc:
        log.error("configuration invalide (%s) : valeurs par défaut", exc)
        return Settings().validate()


class Application:
    """Assemble les morceaux. Garde les références pour que rien ne soit ramassé."""

    def __init__(self, app: QApplication, background: bool, config) -> None:
        self.app = app
        self.settings = load_settings(config)
        self.state = AppState.load()
        language = i18n.init(self.state.language)            # avant de construire le moindre texte
        cjk = ["Microsoft JhengHei UI", "Microsoft YaHei UI"] if language == "zh-Hant" else \
            ["Microsoft YaHei UI", "Microsoft JhengHei UI"]
        QFont.insertSubstitutions(theme.FONT_UI, ["Segoe UI", *cjk, "Malgun Gothic"])   # chinois, coréen
        logging.getLogger("ambilight").info("langue : %s", language)
        self.controller = Controller(self.settings, self.state.modes, self.state.mode, self.state.brightness,
                                     self.state.off_on_lock, threaded_send=True)
        self.sv = Services(self.settings, self.state, self.controller, config)
        self.registered: set[int] = set()
        self.tip_shown = False
        self._whats_new_done = False
        self.apply_theme()

        self.window = MainWindow(self.sv, hotkeys_registered=lambda: self.registered == set(HOTKEYS))
        self.window.setWindowIcon(app.windowIcon())
        self.window.close_handler = self.on_close_request
        self.build_tray()

        self.hotkey_filter = HotkeyFilter(self.on_hotkey)
        app.installNativeEventFilter(self.hotkey_filter)
        self.sv.hotkeys_changed.connect(self.apply_hotkeys)
        self.apply_hotkeys()

        self.sv.theme_changed.connect(self.apply_theme)
        self.sv.restart_requested.connect(self.restart)
        app.styleHints().colorSchemeChanged.connect(lambda *_: self.apply_theme())
        self.sv.power_changed.connect(lambda on: self.power_action.setChecked(on))
        self.sv.mode_changed.connect(self.sync_mode_actions)
        app.aboutToQuit.connect(self.on_quit)

        self.controller.start()
        if self.state.auto_power:
            self.sv.set_power(True)
        if not background:
            self.show_window()
        QTimer.singleShot(1500, self.startup_tasks)
        self.alerts_shown: set[str] = set()
        self.alert_timer = QTimer(self.app, interval=2000)
        self.alert_timer.timeout.connect(self.check_alerts)
        self.alert_timer.start()
        self.update_timer = QTimer(self.app, interval=updater.RECHECK_TIMER * 1000)
        self.update_timer.timeout.connect(lambda: self.sv.updates.check_in_background())
        self.update_timer.start()
        self.sv.updates.changed.connect(self.on_update_available)
        self.on_update_available()

    def check_alerts(self) -> None:
        """Un mode a quelque chose à signaler (ex. vidéo protégée) : une notification, une seule fois par session."""
        alert = self.controller.mode_alert
        if alert and alert not in self.alerts_shown and self.tray.isVisible():
            self.alerts_shown.add(alert)
            self._balloon = "alert"
            self.tray.showMessage(paths.APP_TITLE, alert, QSystemTrayIcon.MessageIcon.Information, 6000)

    def on_update_available(self) -> None:
        """Nouvelle version : entrée dans le menu de l'icône, infobulle, et une notification (une fois par version)."""
        available = self.sv.updates.available
        text = updater.version_text(available) if available else ""
        self.update_action.setText(tr("Installer la version {}…", text))
        self.update_action.setVisible(bool(available))
        self.update_separator.setVisible(bool(available))
        self.tray.setToolTip(paths.APP_TITLE + " · " + tr("version {} disponible", text) if available else paths.APP_TITLE)
        if available and self.state.announced_update != text and self.tray.isVisible():
            self.state.announced_update = text
            self.sv.touch_state()
            self._balloon = "update"
            self.tray.showMessage(tr("{} {} est disponible", paths.APP_TITLE, text),
                                  tr("Clique ici pour voir les nouveautés et mettre à jour."),
                                  QSystemTrayIcon.MessageIcon.Information, 10000)

    def open_versions(self) -> None:
        self.show_window()
        self.window.open_versions()

    def on_balloon_clicked(self) -> None:
        if self._balloon == "update":
            self.open_versions()
        else:
            self.show_window()

    # -- versions ---------------------------------------------------------------
    def startup_tasks(self) -> None:
        """Une fois la fenêtre en place : ménage après une mise à jour, vérification des versions, nouveautés."""
        exe = updater.running_exe()
        if exe is not None:
            updater.cleanup_old(exe)
        self.sv.updates.check_in_background()
        self.maybe_whats_new()

    def maybe_whats_new(self) -> None:
        """Nouveautés : une seule fois, et seulement quand la fenêtre est visible (pas au démarrage en arrière-plan)."""
        if self._whats_new_done or not self.window.isVisible():
            return
        self._whats_new_done = True
        show_whats_new_if_needed(self.window, self.sv)

    # -- thème ---------------------------------------------------------------
    def apply_theme(self) -> None:
        dark = self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        palette = theme.pick(self.state.theme, dark)
        theme.set_current(palette)
        self.app.setStyleSheet(theme.stylesheet(palette))
        for widget in self.app.allWidgets():
            widget.update()

    # -- fenêtre -----------------------------------------------------------------
    def show_window(self) -> None:
        self.window.showNormal() if self.window.isMinimized() else self.window.show()
        self.window.raise_()
        self.window.activateWindow()
        QTimer.singleShot(800, self.maybe_whats_new)

    def build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.app.windowIcon(), self.app)
        self.tray.setToolTip(paths.APP_TITLE)
        menu = QMenu()
        self.update_action = menu.addAction(tr("Installer la nouvelle version…"))
        self.update_action.triggered.connect(self.open_versions)
        self.update_action.setVisible(False)
        self.update_separator = menu.addSeparator()
        self.update_separator.setVisible(False)
        open_action = menu.addAction(tr("Ouvrir {}", paths.APP_TITLE))
        open_action.triggered.connect(self.show_window)
        menu.addSeparator()
        self.power_action = QAction(tr("Lumière allumée"), menu, checkable=True)
        self.power_action.setChecked(self.controller.power)
        self.power_action.triggered.connect(lambda on: self.sv.set_power(on))
        menu.addAction(self.power_action)
        modes_menu = menu.addMenu(tr("Mode"))
        self.mode_group = QActionGroup(modes_menu)
        self.mode_actions = {}
        for mode_cls in MODES:
            action = QAction(tr(mode_cls.title), modes_menu, checkable=True)
            action.setChecked(mode_cls.id == self.state.mode)
            action.triggered.connect(lambda _=False, m=mode_cls.id: self.sv.select_mode(m))
            self.mode_group.addAction(action)
            modes_menu.addAction(action)
            self.mode_actions[mode_cls.id] = action
        menu.addSeparator()
        menu.addAction(tr("Quitter")).triggered.connect(self.quit)
        self.tray.setContextMenu(menu)
        self.tray_menu = menu
        self.tray.activated.connect(self.on_tray)
        self._balloon = ""
        self.tray.messageClicked.connect(self.on_balloon_clicked)
        self.tray.show()

    def on_tray(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.window.hide() if self.window.isVisible() and not self.window.isMinimized() else self.show_window()

    def sync_mode_actions(self, mode_id: str) -> None:
        if mode_id in self.mode_actions:
            self.mode_actions[mode_id].setChecked(True)

    # -- raccourcis ----------------------------------------------------------------
    def apply_hotkeys(self) -> None:
        for hotkey_id in list(self.registered):
            system.unregister_hotkey(hotkey_id)
        self.registered.clear()
        if self.state.hotkeys:
            for hotkey_id, (mods, vk) in HOTKEYS.items():
                if system.register_hotkey(hotkey_id, mods, vk):
                    self.registered.add(hotkey_id)
                else:
                    log.warning("raccourci %s déjà pris par une autre application", hotkey_id)
        checks = getattr(self.window, "pages", {}).get("checks")
        if checks is not None and checks.isVisible():
            checks.refresh()

    def on_hotkey(self, hotkey_id: int) -> None:
        if hotkey_id == 1:
            self.sv.toggle_power()
        elif hotkey_id == 2:
            self.sv.next_mode()
        elif hotkey_id in (3, 4):
            step = 0.1 if hotkey_id == 3 else -0.1
            self.sv.set_brightness(round(self.state.brightness + step, 2))

    # -- fermeture ---------------------------------------------------------------------
    def on_close_request(self, event) -> bool:
        """✕ de la fenêtre : réduit dans la zone de notification (si l'option est active). Renvoie True si géré."""
        if not (self.state.close_to_tray and self.tray.isVisible()):
            return False
        event.ignore()
        self.window.hide()
        if not self.tip_shown:
            self.tip_shown = True
            self.tray.showMessage(paths.APP_TITLE, tr("Toujours actif dans la zone de notification."),
                                  QSystemTrayIcon.MessageIcon.NoIcon, 2500)
        return True

    def quit(self) -> None:
        self.app.quit()

    def restart(self) -> None:
        """Relance l'app (nouvelle langue) : la nouvelle instance attend que celle-ci soit fermée."""
        self.sv.flush()
        try:
            updater.relaunch(updated=False)
        except OSError as exc:
            log.error("redémarrage impossible : %s", exc)
            self.sv.notice.emit(tr("Redémarrage impossible : {}", exc))
            return
        self.app.quit()

    def on_quit(self) -> None:
        for hotkey_id in list(self.registered):
            system.unregister_hotkey(hotkey_id)
        self.sv.flush()
        self.controller.shutdown(turn_off=self.state.off_on_exit)
        self.tray.hide()


def other_instance_running() -> bool:
    """Si une instance tourne déjà, lui demande de s'afficher et renvoie True."""
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if socket.waitForConnected(300):
        socket.write(b"show")
        socket.flush()
        socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        return True
    return False


def run_app(background: bool = False, config=None, wait_pid: int | None = None, updated: bool = False) -> int:
    setup_logging()
    if wait_pid:                      # redémarrage après une mise à jour : on attend la fin de l'ancien processus
        updater.wait_for_pid(wait_pid)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(paths.APP_TITLE)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(make_icon())
    font = QFont(theme.FONT_UI)
    font.setPixelSize(13)
    app.setFont(font)

    if other_instance_running():
        return 0
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)

    application = Application(app, background, config)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), application.show_window()))
    log.info("démarré %s (%s%s)", paths.VERSION, "arrière-plan" if background else "fenêtre", ", mis à jour" if updated else "")
    code = app.exec()
    server.close()
    return code
