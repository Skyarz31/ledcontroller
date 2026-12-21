"""Versions : vérification en arrière-plan, fenêtre « Versions » (mise à jour, retour arrière) et « Nouveautés »."""
from __future__ import annotations

import html
import logging
import os
import re
import threading
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QMessageBox, QProgressBar, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import i18n, paths, updater
from ..updater import DownloadCancelled, ReleaseInfo, UpdateError, Updater
from .widgets import Card, button, label
from ..i18n import decimal, tr

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------- notes
def notes_to_html(markdown: str) -> str:
    """Markdown minimal des notes : titres `###`, puces `- ` et **gras**. Tout le reste est du texte."""
    def inline(text: str) -> str:
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))

    out: list[str] = []
    in_list = False
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("- "):
            if not in_list:
                out.append('<ul style="margin:2px 0 6px 0; padding-left:16px">')
                in_list = True
            out.append(f'<li style="margin-bottom:3px">{inline(line[2:])}</li>')
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("#"):
            out.append(f'<p style="margin:10px 0 3px 0"><b>{inline(line.lstrip("#").strip())}</b></p>')
        elif line:
            out.append(f'<p style="margin:3px 0">{inline(line)}</p>')
    if in_list:
        out.append("</ul>")
    return "".join(out)


def human_size(size: int) -> str:
    return decimal(tr("{:.1f} Mo", size / 1e6)) if size else ""


# ---------------------------------------------------------------------------- vérification en arrière-plan
class UpdateWatcher(QObject):
    """Sait si une version plus récente existe. Au plus une interrogation de GitHub toutes les 4 h, jamais d'installation seule.

    `check_in_background` est appelé au démarrage puis régulièrement : l'app reste ouverte des jours dans la zone de
    notification, une version publiée entre-temps doit quand même être vue.
    """
    changed = Signal()
    _fetched = Signal(object)

    def __init__(self, services, make_updater=Updater) -> None:
        super().__init__()
        self.sv = services
        self.available: updater.Version | None = None
        self._make_updater = make_updater
        self._fetched.connect(self.apply)

    def check_in_background(self, now: float | None = None) -> bool:
        """Lance la vérification si elle est permise et due. Renvoie vrai si une interrogation part."""
        state = self.sv.state
        sample = os.environ.get("LEDCONTROLLER_SAMPLE_RELEASES")
        if not state.check_updates or os.environ.get("LEDCONTROLLER_NO_UPDATE_CHECK") \
                or (os.environ.get("LEDCONTROLLER_NO_DEVICE") and not sample):
            return False
        known = updater.parse_version(state.known_latest)
        if known and known > updater.current_version():
            self._set(known)
        if (now if now is not None else time.time()) - state.last_update_check < updater.CHECK_EVERY:
            return False
        threading.Thread(target=self._work, name="leds-updates", daemon=True).start()
        return True

    def _work(self) -> None:
        try:
            releases = self._make_updater().list_releases()
        except Exception as exc:               # hors ligne, limite de GitHub... : on réessaiera au prochain démarrage
            log.info("vérification des versions impossible : %s", exc)
            return
        self._fetched.emit(releases)

    def apply(self, releases: list[ReleaseInfo]) -> None:
        """Mémorise la dernière version publiée (appelé aussi par la fenêtre Versions après une vérification manuelle)."""
        state = self.sv.state
        state.last_update_check = time.time()
        latest = next((r for r in releases if r.has_asset), None)
        state.known_latest = latest.text if latest else ""
        self.sv.touch_state()
        self._set(latest.version if latest and latest.version > updater.current_version() else None)

    def _set(self, version) -> None:
        if self.available != version:
            self.available = version
            self.changed.emit()


# ---------------------------------------------------------------------------- nouveautés
class WhatsNewDialog(QDialog):
    def __init__(self, parent, notes: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Nouveautés · {} {}", paths.APP_TITLE, paths.VERSION))
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label(f"{paths.APP_TITLE} {paths.VERSION}", "section"))
        layout.addWidget(label(tr("Voici ce qui a changé depuis la version précédente."), "small"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = label("", wrap=True)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setText(notes_to_html(notes))
        body.setAlignment(Qt.AlignmentFlag.AlignTop)
        body.setContentsMargins(2, 2, 8, 2)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = button(tr("C'est noté"), "primary", self.accept)
        row.addWidget(self.ok)
        layout.addLayout(row)


def show_whats_new_if_needed(parent, services, notes_for=updater.embedded_notes) -> bool:
    """Affiche les nouveautés une seule fois, au premier lancement d'une version installée par-dessus une autre.

    Une première installation reste silencieuse. Renvoie vrai si la fenêtre a été affichée.
    """
    state = services.state
    if state.last_run_version == paths.VERSION:
        return False
    previous = state.last_run_version
    state.last_run_version = paths.VERSION
    services.touch_state()
    if not previous:
        return False
    notes = notes_for(i18n.current)
    if not notes:
        return False
    WhatsNewDialog(parent, notes).exec()
    return True


# ---------------------------------------------------------------------------- fenêtre Versions
class ReleaseCard(Card):
    def __init__(self, owner: "VersionsDialog", release: ReleaseInfo, latest: bool) -> None:
        super().__init__()
        self.owner, self.release = owner, release
        current = updater.current_version()
        outer = QVBoxLayout()
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        badges = []
        if release.version == current:
            badges.append(tr("installée"))
        if latest:
            badges.append(tr("dernière version"))
        title = release.text + (f"  ·  {' · '.join(badges)}" if badges else "")
        self.title = label(title, "rowTitle")
        facts = [part for part in (release.published, human_size(release.asset_size)) if part]
        self.facts = label("  ·  ".join(facts) if release.has_asset else tr("Aucun fichier pour cette version"), "small")
        texts.addWidget(self.title)
        texts.addWidget(self.facts)
        row.addLayout(texts, 1)
        self.notes_button = button(tr("Notes"), "ghost", self._toggle_notes)
        row.addWidget(self.notes_button)
        if release.version == current:
            text, kind = tr("Réinstaller"), "secondary"
        elif release.version > current:
            text, kind = tr("Mettre à jour"), "primary"
        else:
            text, kind = tr("Installer"), "secondary"
        self.action = button(text, kind, lambda: owner.install(release, self))
        self.action.setEnabled(release.has_asset)
        row.addWidget(self.action)
        outer.addLayout(row)

        self.notes = label("", wrap=True)
        self.notes.setTextFormat(Qt.TextFormat.RichText)
        self.notes.hide()
        outer.addWidget(self.notes)

        self.progress_box = QWidget()
        pl = QHBoxLayout(self.progress_box)
        pl.setContentsMargins(0, 0, 0, 0)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.progress_text = label("", "small")
        self.cancel = button(tr("Annuler"), "ghost", owner.cancel_download)
        pl.addWidget(self.bar, 1)
        pl.addWidget(self.progress_text)
        pl.addWidget(self.cancel)
        outer.addWidget(self.progress_box)
        self.progress_box.hide()
        self.vbox.addLayout(outer)
        self._notes_loaded = False
        self._started = 0.0

    def _toggle_notes(self) -> None:
        show = self.notes.isHidden()
        self.notes.setVisible(show)
        self.notes_button.setText(tr("Masquer") if show else tr("Notes"))
        if show and not self._notes_loaded:
            self._notes_loaded = True
            self.notes.setText(tr("Chargement…"))
            self.owner.load_notes(self.release)

    def set_notes(self, text: str) -> None:
        self.notes.setText(notes_to_html(text) if text.strip() else tr("Pas de notes pour cette version."))

    def begin_download(self) -> None:
        self._started = time.monotonic()
        self.action.setEnabled(False)
        self.notes_button.setEnabled(False)
        self.bar.setRange(0, 0)
        self.progress_text.setText(tr("Préparation…"))
        self.progress_box.show()

    def show_progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done)
        speed = done / max(0.001, time.monotonic() - self._started)
        self.progress_text.setText(decimal(tr("{:.1f} / {:.1f} Mo · {:.1f} Mo/s", done / 1e6, total / 1e6, speed / 1e6)))

    def show_status(self, text: str) -> None:
        self.bar.setRange(0, 0)
        self.progress_text.setText(text)
        self.cancel.setEnabled(False)

    def reset(self) -> None:
        self.progress_box.hide()
        self.cancel.setEnabled(True)
        self.action.setEnabled(self.release.has_asset)
        self.notes_button.setEnabled(True)


class VersionsDialog(QDialog):
    """Toutes les versions publiées, avec leurs notes : mettre à jour ou revenir en arrière tient en un clic."""
    releases_ready = Signal(object)
    check_failed = Signal(str)
    progress = Signal(int, int)
    downloaded = Signal(str, str)           # fichier vérifié, message d'erreur
    notes_ready = Signal(str, str)

    def __init__(self, parent, services, make_updater=Updater, quit_app=None) -> None:
        super().__init__(parent)
        self.sv = services
        self._updater = make_updater()
        self._quit = quit_app or QApplication.quit
        self._cancel = threading.Event()
        self._cards: dict[str, ReleaseCard] = {}
        self._busy = False
        self._release_in_progress: ReleaseInfo | None = None
        self.setWindowTitle(tr("Versions"))
        self.resize(720, 640)
        self.setMinimumSize(540, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label(f"{paths.APP_TITLE} {paths.VERSION}", "section"))
        self.status = label("", "small", wrap=True)
        titles.addWidget(self.status)
        head.addLayout(titles, 1)
        self.check = button(tr("Vérifier"), "secondary", self.refresh)
        head.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_host = QWidget()
        self.list = QVBoxLayout(self.list_host)
        self.list.setContentsMargins(0, 0, 6, 0)
        self.list.setSpacing(10)
        self.list.addStretch(1)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)
        root.addWidget(label(tr("Rien n'est installé sans ton clic. Tes réglages sont conservés quand tu changes de version."),
                             "small", wrap=True))

        self.releases_ready.connect(self._show_releases)
        self.check_failed.connect(self._check_failed)
        self.progress.connect(self._progress)
        self.downloaded.connect(self._downloaded)
        self.notes_ready.connect(self._notes_ready)
        self.refresh()

    @staticmethod
    def _emit(signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:            # la fenêtre a été fermée pendant que le thread travaillait
            pass

    # -- liste --------------------------------------------------------------
    def refresh(self) -> None:
        if self._busy:
            return
        self.check.setEnabled(False)
        self.status.setText(tr("Vérification…"))

        def work() -> None:
            try:
                self._emit(self.releases_ready, self._updater.list_releases())
            except UpdateError as exc:
                self._emit(self.check_failed, str(exc))
            except Exception as exc:
                self._emit(self.check_failed, tr("Vérification impossible : {}", exc))

        threading.Thread(target=work, name="leds-versions", daemon=True).start()

    def _check_failed(self, message: str) -> None:
        self.status.setText(tr("Impossible de vérifier : {}", message))
        self.check.setEnabled(True)

    def _show_releases(self, releases: list[ReleaseInfo]) -> None:
        self.check.setEnabled(True)
        watcher = getattr(self.sv, "updates", None)
        if watcher is not None:
            watcher.apply(releases)
        latest = next((r for r in releases if r.has_asset), None)
        if latest and latest.version > updater.current_version():
            self.status.setText(tr("La version {} est disponible.", latest.text))
        else:
            self.status.setText(tr("Tu as la dernière version."))
        while self.list.count() > 1:
            item = self.list.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().setParent(None)
                item.widget().deleteLater()
        self._cards.clear()
        for release in releases:
            card = ReleaseCard(self, release, release is latest)
            self._cards[release.tag] = card
            self.list.insertWidget(self.list.count() - 1, card)
        if not releases:
            self.list.insertWidget(0, label(tr("Aucune version publiée pour le moment."), "muted"))

    # -- notes ----------------------------------------------------------------
    def load_notes(self, release: ReleaseInfo) -> None:
        def work() -> None:
            try:
                text = self._updater.notes(release, i18n.current)
            except Exception:
                text = release.body
            self._emit(self.notes_ready, release.tag, text)

        threading.Thread(target=work, name="leds-notes", daemon=True).start()

    def _notes_ready(self, tag: str, text: str) -> None:
        if tag in self._cards:
            self._cards[tag].set_notes(text)

    # -- installation -------------------------------------------------------------
    def _ask(self, title: str, text: str, yes: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text, QMessageBox.StandardButton.NoButton, self)
        confirm = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is confirm

    def install(self, release: ReleaseInfo, card: ReleaseCard) -> None:
        if self._busy:
            return
        exe = updater.running_exe()
        if exe is None:
            QMessageBox.information(self, tr("Installation impossible"), tr("Le programme est lancé depuis les sources : "
                                    "il n'y a pas d'exécutable à remplacer. Utilise LedController.exe."))
            return
        if not updater.can_write_next_to(exe):
            QMessageBox.warning(self, tr("Installation impossible"),
                                tr("Le programme ne peut pas écrire dans son dossier ({}). Déplace LedController.exe dans "
                                   "un dossier qui t'appartient, puis réessaie. Il ne demande jamais de droits "
                                   "d'administrateur.", exe.parent))
            return
        current = updater.current_version()
        if release.version == current:
            ok = self._ask(tr("Réinstaller"), tr("Réinstaller la version {} ? Le programme redémarre. Tes réglages sont conservés.", release.text), tr("Réinstaller"))
        elif release.version > current:
            ok = self._ask(tr("Mettre à jour"), tr("Passer à la version {} ? Le programme redémarre. Tes réglages sont conservés.", release.text), tr("Mettre à jour"))
        else:
            ok = self._ask(tr("Changer de version"), tr("Revenir à la version {} ? Le programme redémarre. Tes réglages sont conservés, mais ce qui a été ajouté depuis peut manquer.", release.text), tr("Installer"))
        if not ok:
            return
        self._busy = True
        self.check.setEnabled(False)
        self._cancel = threading.Event()
        self._release_in_progress = release
        self._exe = exe
        card.begin_download()

        def work() -> None:
            try:
                path = self._updater.download(release, exe, lambda done, total: self._emit(self.progress, done, total), self._cancel)
                self._emit(self.downloaded, str(path), "")
            except DownloadCancelled:
                self._emit(self.downloaded, "", "cancel")
            except UpdateError as exc:
                self._emit(self.downloaded, "", str(exc))
            except Exception as exc:
                self._emit(self.downloaded, "", tr("Téléchargement impossible : {}", exc))

        threading.Thread(target=work, name="leds-download", daemon=True).start()

    def cancel_download(self) -> None:
        self._cancel.set()

    def _progress(self, done: int, total: int) -> None:
        card = self._cards.get(self._release_in_progress.tag) if self._release_in_progress else None
        if card is not None:
            card.show_progress(done, total)

    def _downloaded(self, path: str, error: str) -> None:
        release = self._release_in_progress
        card = self._cards.get(release.tag) if release else None
        if error:
            self._busy = False
            self.check.setEnabled(True)
            if card is not None:
                card.reset()
            if error != "cancel":
                self.status.setText(tr("Installation impossible : {}", error))
                self.sv.notice.emit(tr("Installation impossible : {}", error))
            return
        if card is not None:
            card.show_status(tr("Installation…"))
        try:
            updater.install(path, self._exe)
            updater.relaunch(self._exe)
        except OSError as exc:
            log.error("installation impossible : %s", exc)
            self._busy = False
            self.check.setEnabled(True)
            if card is not None:
                card.reset()
            self.status.setText(tr("Installation impossible : {}", exc))
            return
        self.sv.flush()
        self._quit()

    def done(self, result: int) -> None:
        self._cancel.set()
        super().done(result)
