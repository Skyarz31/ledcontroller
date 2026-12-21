"""Fenêtre principale : rail de navigation à gauche, barre de titre dessinée, pages à droite."""
from __future__ import annotations

import sys
from ctypes import wintypes

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import paths, updater
from . import theme
from .calibration import CalibrationWindow
from .pages import AboutPage, ChecksPage, HardwarePage, ModesPage, SystemPage
from .services import Services
from .versions import VersionsDialog
from .widgets import (NavButton, RailToggle, StatusDot, accent_gradient, button, icon_font, label, repolish,
                      text_font)
from ..i18n import later, tr

WM_NCHITTEST = 0x0084
HT = dict(client=1, caption=2, left=10, right=11, top=12, topleft=13, topright=14,
          bottom=15, bottomleft=16, bottomright=17)
BORDER = 7
CAPTION_HEIGHT = 40
CAPTION_BUTTONS_WIDTH = 46 * 3


class Logo(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(76)

    def paintEvent(self, _event) -> None:
        r = theme.rail()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tile = QRectF(22, 26, 30, 30)
        painter.setPen(Qt.PenStyle.NoPen)
        gradient = QLinearGradient(tile.topLeft(), tile.bottomRight())
        gradient.setColorAt(0, QColor(r.tile_from))
        gradient.setColorAt(1, QColor(r.tile_to))
        painter.setBrush(gradient)
        painter.drawRoundedRect(tile, 8, 8)
        painter.setPen(QColor(r.tile_fg))
        painter.setFont(icon_font(16))
        painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, "")
        painter.setPen(QColor(r.text))
        painter.setFont(text_font(17, QFont.Weight.DemiBold))
        painter.drawText(QRectF(63, 26, 160, 30), Qt.AlignmentFlag.AlignVCenter, paths.APP_TITLE)


class MainWindow(QWidget):
    PAGES = (
        ("modes", "", later("Modes")),
        ("hardware", "", later("Matériel")),
        ("system", "", later("Système")),
        ("checks", "", later("Vérifications")),
    )

    def __init__(self, services: Services, hotkeys_registered) -> None:
        super().__init__()
        self.sv = services
        self.setObjectName("Root")
        self.setWindowTitle(paths.APP_TITLE)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.resize(1180, 780)
        self.setMinimumSize(900, 600)

        root = QHBoxLayout(self)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)

        # -- rail ------------------------------------------------------------
        rail = QWidget()
        rail.setObjectName("Rail")
        rail.setFixedWidth(228)
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(0, 0, 0, 14)
        rl.setSpacing(2)
        rl.addWidget(Logo())
        self.nav: dict[str, NavButton] = {}
        for key, icon, text in self.PAGES:
            btn = NavButton(icon, tr(text))
            btn.clicked.connect(lambda _=False, k=key: self.show_page(k))
            rl.addWidget(btn)
            self.nav[key] = btn
        rl.addStretch(1)
        self.expert = RailToggle("", tr("Mode expert"), services.state.expert)
        self.expert.toggledByUser.connect(services.set_expert)
        rl.addWidget(self.expert)
        about = NavButton("", tr("À propos"))
        about.clicked.connect(lambda: self.show_page("about"))
        rl.addWidget(about)
        self.nav["about"] = about
        status_row = QHBoxLayout()
        status_row.setContentsMargins(24, 8, 14, 0)
        self.rail_dot = StatusDot()
        self.rail_status = label("", "small")
        status_row.addWidget(self.rail_dot)
        status_row.addSpacing(6)
        status_row.addWidget(self.rail_status, 1)
        rl.addLayout(status_row)
        self.version_badge = button("", "badge", self.open_versions)
        self.version_badge.setToolTip(tr("Versions : mettre à jour ou revenir en arrière"))
        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(16, 2, 14, 0)
        badge_row.addWidget(self.version_badge, 0, Qt.AlignmentFlag.AlignLeft)
        rl.addLayout(badge_row)
        root.addWidget(rail)

        # -- contenu -----------------------------------------------------------
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(0)
        bar.addStretch(1)
        self.min_btn = self._caption("", self.showMinimized)
        self.max_btn = self._caption("", self._toggle_maximize)
        close_btn = self._caption("", self.close)
        close_btn.setProperty("close", True)
        for b in (self.min_btn, self.max_btn, close_btn):
            bar.addWidget(b)
        right.addLayout(bar)
        self.update_banner = self._build_update_banner()
        banner_row = QHBoxLayout()
        banner_row.setContentsMargins(36, 0, 36, 10)
        banner_row.addWidget(self.update_banner)
        right.addLayout(banner_row)
        self._banner_dismissed = None                   # version dont le bandeau a été fermé (« Plus tard »)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        root.addLayout(right, 1)

        self.pages = {
            "modes": ModesPage(services),
            "hardware": HardwarePage(services),
            "system": SystemPage(services),
            "checks": ChecksPage(services, hotkeys_registered),
            "about": AboutPage(services),
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        self.show_page("modes")
        services.updates.changed.connect(self.update_version_badge)
        self.update_version_badge()

        self.toast = QLabel(self)                       # message court en bas de la fenêtre (a un parent : pas de fenêtre à part)
        self.toast.setProperty("toast", True)
        self.toast.setWordWrap(True)
        self.toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast.hide()
        self._toast_timer = QTimer(self, singleShot=True, interval=5000)
        self._toast_timer.timeout.connect(self.toast.hide)
        services.notice.connect(self.show_toast)

        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._status)
        self.timer.start()
        self._status()

    def show_toast(self, text: str) -> None:
        self.toast.setText(text)
        self.toast.setMaximumWidth(max(300, self.width() - 228 - 120))
        self.toast.adjustSize()
        self._place_toast()
        self.toast.show()
        self.toast.raise_()
        self._toast_timer.start()

    def _place_toast(self) -> None:
        x = 228 + (self.width() - 228 - self.toast.width()) // 2
        self.toast.move(max(228, x), self.height() - self.toast.height() - 26)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.toast.isVisible():
            self._place_toast()

    def _caption(self, glyph: str, slot) -> QPushButton:
        btn = QPushButton(glyph)
        btn.setProperty("kind", "caption")
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(slot)
        return btn

    def _build_update_banner(self) -> QFrame:
        """Bandeau en haut de chaque page quand une version plus récente est publiée."""
        banner = QFrame()
        banner.setProperty("banner", True)
        row = QHBoxLayout(banner)
        row.setContentsMargins(18, 12, 12, 12)
        row.setSpacing(12)
        glyph = QLabel("\ue895")                       # Segoe Fluent : flèche de mise à jour
        glyph.setFont(icon_font(20))
        row.addWidget(glyph)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.banner_title = label("", "rowTitle")
        self.banner_text = label("", "small")
        texts.addWidget(self.banner_title)
        texts.addWidget(self.banner_text)
        row.addLayout(texts, 1)
        later_btn = button(tr("Plus tard"), "secondary", self._dismiss_banner)
        self.banner_install = button(tr("Voir et installer"), "primary", self.open_versions)
        row.addWidget(later_btn)
        row.addWidget(self.banner_install)
        banner.hide()
        return banner

    def _dismiss_banner(self) -> None:
        self._banner_dismissed = self.sv.updates.available
        self.update_banner.hide()

    def update_version_badge(self) -> None:
        available = self.sv.updates.available
        self.version_badge.setText("↑ " + tr("{} disponible", updater.version_text(available)) if available
                                   else f"v{paths.VERSION}")
        self.version_badge.setProperty("update", bool(available))
        repolish(self.version_badge)
        if available and available != self._banner_dismissed:
            self.banner_title.setText(tr("La version {} est disponible", updater.version_text(available)))
            self.banner_text.setText(tr("Tu as la {}. Les nouveautés s'affichent avant d'installer ; tes réglages sont "
                                        "gardés.", paths.VERSION))
            self.update_banner.show()
        else:
            self.update_banner.hide()

    def open_versions(self) -> None:
        if getattr(self, "_versions", None) is not None:      # déjà ouverte (ex. clic sur la notification) : devant
            self._versions.raise_()
            self._versions.activateWindow()
            return
        self._versions = VersionsDialog(self, self.sv)
        try:
            self._versions.exec()
        finally:
            self._versions = None

    def open_calibration(self) -> None:
        """Lance l'assistant de calibration en plein écran sur l'écran capturé (une seule fois à la fois)."""
        if getattr(self, "_calibration", None) is not None:
            self._calibration.raise_()
            return
        self.sv.controller.stop_test()
        wizard = CalibrationWindow(self.sv)
        self._calibration = wizard
        wizard.done.connect(self._calibration_done)
        wizard.open()

    def _calibration_done(self, kept: bool) -> None:
        wizard, self._calibration = self._calibration, None
        if wizard is not None:
            wizard.deleteLater()
        self.sv.notice.emit(tr("Calibration enregistrée.") if kept else tr("Calibration annulée : réglages d'avant remis."))
        self.sv.calibration_changed.emit()
        self.raise_()
        self.activateWindow()

    def show_page(self, key: str) -> None:
        self.nav[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])

    def _toggle_maximize(self) -> None:
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def closeEvent(self, event) -> None:
        handler = getattr(self, "close_handler", None)
        if not (handler and handler(event)):
            super().closeEvent(event)
            QApplication.instance().quit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if hasattr(self, "max_btn"):
            self.max_btn.setText("" if self.isMaximized() else "")

    def _status(self) -> None:
        st = self.sv.controller.status
        if st.connected:
            level, text = "ok", tr("Contrôleur connecté")
        elif "démo" in st.device:
            level, text = "info", tr("Mode démo")
        else:
            level, text = "danger", tr("Contrôleur absent")
        self.rail_dot.set_level(level)
        self.rail_status.setText(text)

    # -- fenêtre sans bordure : déplacement et redimensionnement par Windows ----
    def nativeEvent(self, event_type, message):
        if sys.platform == "win32" and event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_NCHITTEST:
                return True, self._hit_test()
        return False, 0

    def _hit_test(self) -> int:
        pos = self.mapFromGlobal(QCursor.pos())
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        if not self.isMaximized():
            left, right = x < BORDER, x >= w - BORDER
            top, bottom = y < BORDER, y >= h - BORDER
            if top and left:
                return HT["topleft"]
            if top and right:
                return HT["topright"]
            if bottom and left:
                return HT["bottomleft"]
            if bottom and right:
                return HT["bottomright"]
            if left:
                return HT["left"]
            if right:
                return HT["right"]
            if top:
                return HT["top"]
            if bottom:
                return HT["bottom"]
        if y < CAPTION_HEIGHT and x < w - CAPTION_BUTTONS_WIDTH:
            return HT["caption"]
        return HT["client"]
