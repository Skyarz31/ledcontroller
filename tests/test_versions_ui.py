"""Interface des versions : badge, fenêtre Versions (mise à jour, retour arrière), nouveautés, vérification en arrière-plan, CLI."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LEDCONTROLLER_NO_DEVICE"] = "1"

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ambilight import cli, paths, updater  # noqa: E402
from ambilight.appstate import AppState  # noqa: E402
from ambilight.config import Settings  # noqa: E402
from ambilight.controller import Controller  # noqa: E402
from ambilight.ui import theme, versions  # noqa: E402
from ambilight.ui.services import Services  # noqa: E402
from ambilight.ui.window import MainWindow  # noqa: E402
from tests.test_updater import GOOD, GOOD_SHA, asset, release  # noqa: E402

app = QApplication.instance() or QApplication([])
CURRENT = paths.VERSION                                   # 1.1.0


def pump(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


def listing(*tags):
    return updater.parse_releases(json.dumps([
        release(tag, [asset("LedController.exe", len(GOOD), GOOD_SHA, tag=tag)]) for tag in tags]))


class FakeUpdater:
    """Remplace le moteur : pas de réseau. `files` : dossier où écrire le « téléchargement »."""

    def __init__(self, releases, error=None, notes="### Nouveau\n- **Gras** et <b>html</b>"):
        self.releases, self.error, self.text = releases, error, notes
        self.downloads = []

    def list_releases(self):
        if self.error:
            raise updater.UpdateError(self.error)
        return self.releases

    def notes(self, release, lang="fr"):
        return self.text

    def download(self, release, target_exe, progress=None, cancel=None):
        if self.error == "download":
            raise updater.UpdateError("La somme de contrôle ne correspond pas : le fichier est corrompu ou a été modifié.")
        self.downloads.append(release.text)
        path = Path(str(target_exe) + ".download")
        path.write_bytes(b"MZ-" + release.text.encode())
        if progress:
            progress(len(GOOD) // 2, len(GOOD))
            progress(len(GOOD), len(GOOD))
        return path


class Base(unittest.TestCase):
    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        os.environ["LEDCONTROLLER_HOME"] = self._home.name
        theme.set_current(theme.VICE_NIGHT)
        app.setStyleSheet(theme.stylesheet(theme.VICE_NIGHT))
        self.settings = Settings().validate()
        self.state = AppState()
        self.controller = Controller(self.settings, self.state.modes, self.state.mode)
        self.sv = Services(self.settings, self.state, self.controller)
        self.window = MainWindow(self.sv, hotkeys_registered=lambda: True)
        self.exe = Path(self._home.name) / "LedController.exe"
        self.exe.write_bytes(b"MZ-current")

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self._home.cleanup()
        os.environ.pop("LEDCONTROLLER_HOME", None)


class FakeTray:
    def __init__(self):
        self.messages, self.tip = [], ""

    def isVisible(self):
        return True

    def setToolTip(self, text):
        self.tip = text

    def showMessage(self, title, text, *args):
        self.messages.append((title, text))


class TrayAnnouncement(Base):
    """Icône de notification : la plupart du temps la fenêtre est fermée, c'est là qu'il faut le dire."""

    def fake_app(self):
        from types import SimpleNamespace

        from PySide6.QtGui import QAction

        from ambilight.ui.app import Application
        fake = SimpleNamespace(sv=self.sv, state=self.state, tray=FakeTray(), _balloon="",
                               update_action=QAction("x"), update_separator=QAction("y"))
        self.sv.updates.changed.connect(lambda: Application.on_update_available(fake))
        Application.on_update_available(fake)                    # comme au démarrage de l'app
        return fake

    def test_a_new_version_is_announced_once_with_a_menu_entry(self):
        fake = self.fake_app()
        self.assertFalse(fake.update_action.isVisible())
        self.sv.updates._set((9, 0, 0))
        self.assertEqual(len(fake.tray.messages), 1)
        self.assertIn("9.0.0", fake.tray.messages[0][0])
        self.assertEqual(fake._balloon, "update")
        self.assertTrue(fake.update_action.isVisible())
        self.assertIn("9.0.0", fake.update_action.text())
        self.assertIn("9.0.0", fake.tray.tip)
        self.assertEqual(self.state.announced_update, "9.0.0")
        self.sv.updates._set(None)
        self.sv.updates._set((9, 0, 0))                          # revue plus tard (ou au prochain démarrage) : pas de doublon
        self.assertEqual(len(fake.tray.messages), 1)
        self.sv.updates._set((9, 1, 0))
        self.assertEqual(len(fake.tray.messages), 2)

    def test_the_entry_disappears_once_up_to_date(self):
        fake = self.fake_app()
        self.sv.updates._set((9, 0, 0))
        self.sv.updates._set(None)
        self.assertFalse(fake.update_action.isVisible())
        self.assertNotIn("disponible", fake.tray.tip)

    def test_the_announcement_survives_a_restart(self):
        self.state.announced_update = "9.0.0"
        self.state.save(Path(self._home.name) / "app.json")
        self.assertEqual(AppState.load(Path(self._home.name) / "app.json").announced_update, "9.0.0")


class Notes(unittest.TestCase):
    def test_markdown_lite_is_rendered_and_html_is_escaped(self):
        out = versions.notes_to_html("### Titre\n- un **gras**\n- <script>x</script>\n\nTexte & plus")
        self.assertIn("<b>Titre</b>", out)
        self.assertEqual(out.count("<li"), 2)
        self.assertIn("<b>gras</b>", out)
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertIn("&amp;", out)
        self.assertEqual(versions.notes_to_html(""), "")


class Badge(Base):
    def test_badge_shows_the_version_then_the_available_update(self):
        self.assertEqual(self.window.version_badge.text(), f"v{CURRENT}")
        self.assertFalse(self.window.version_badge.property("update"))
        self.sv.updates._set((9, 0, 0))
        self.assertEqual(self.window.version_badge.text(), "↑ 9.0.0 disponible")
        self.assertTrue(self.window.version_badge.property("update"))
        self.sv.updates._set(None)
        self.assertEqual(self.window.version_badge.text(), f"v{CURRENT}")

    def test_clicking_the_badge_opens_the_versions_window(self):
        with mock.patch.object(versions.VersionsDialog, "exec", autospec=True) as opened:
            self.window.version_badge.click()
        self.assertTrue(opened.called)

    def test_a_banner_announces_the_update_on_every_page(self):
        self.assertTrue(self.window.update_banner.isHidden())
        self.sv.updates._set((9, 0, 0))
        self.assertFalse(self.window.update_banner.isHidden())
        self.assertIn("9.0.0", self.window.banner_title.text())
        self.assertIn(CURRENT, self.window.banner_text.text())
        self.window.show_page("hardware")                        # au-dessus des pages : visible partout
        self.assertFalse(self.window.update_banner.isHidden())
        self.sv.updates._set(None)
        self.assertTrue(self.window.update_banner.isHidden())

    def test_later_hides_the_banner_until_a_newer_version(self):
        self.sv.updates._set((9, 0, 0))
        self.window._dismiss_banner()
        self.assertTrue(self.window.update_banner.isHidden())
        self.sv.updates.changed.emit()                           # une autre vérification : même version, rien
        self.assertTrue(self.window.update_banner.isHidden())
        self.sv.updates._set((9, 1, 0))
        self.assertFalse(self.window.update_banner.isHidden())

    def test_the_banner_button_opens_the_versions_window(self):
        self.sv.updates._set((9, 0, 0))
        with mock.patch.object(versions.VersionsDialog, "exec", autospec=True) as opened:
            self.window.banner_install.click()
        self.assertTrue(opened.called)
        self.assertIsNone(self.window._versions)                  # refermée : on pourra la rouvrir

    def test_the_app_keeps_checking_while_it_runs(self):
        self.assertLess(updater.RECHECK_TIMER, updater.CHECK_EVERY)
        self.assertLessEqual(updater.CHECK_EVERY, 6 * 3600)

    def test_system_page_has_the_updates_switch(self):
        page = self.window.pages["system"]
        self.assertTrue(page.check_updates.isChecked())
        page.check_updates.toggledByUser.emit(False)
        self.assertFalse(self.state.check_updates)


class Watcher(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("LEDCONTROLLER_NO_DEVICE", None)
        os.environ.pop("LEDCONTROLLER_NO_UPDATE_CHECK", None)

    def watcher(self, releases=None, error=None):
        fake = FakeUpdater(releases if releases is not None else listing("v9.0.0", f"v{CURRENT}"), error)
        self.sv.updates._make_updater = lambda: fake
        return self.sv.updates

    def test_a_newer_release_is_remembered_and_announced(self):
        watcher = self.watcher()
        seen = []
        watcher.changed.connect(lambda: seen.append(watcher.available))
        self.assertTrue(watcher.check_in_background())
        self.assertTrue(pump(lambda: watcher.available is not None))
        self.assertEqual(watcher.available, (9, 0, 0))
        self.assertEqual(self.state.known_latest, "9.0.0")
        self.assertGreater(self.state.last_update_check, 0)
        self.assertEqual(seen, [(9, 0, 0)])

    def test_at_most_one_request_every_twelve_hours(self):
        watcher = self.watcher()
        self.state.last_update_check = time.time() - 3600
        self.assertFalse(watcher.check_in_background())
        self.state.last_update_check = time.time() - 13 * 3600
        self.assertTrue(watcher.check_in_background())
        pump(lambda: watcher.available is not None)

    def test_the_cached_answer_lights_the_badge_without_any_request(self):
        watcher = self.watcher()
        self.state.known_latest, self.state.last_update_check = "9.1.0", time.time()
        self.assertFalse(watcher.check_in_background())
        self.assertEqual(watcher.available, (9, 1, 0))

    def test_switched_off_means_no_request_at_all(self):
        watcher = self.watcher()
        self.state.check_updates = False
        self.assertFalse(watcher.check_in_background())

    def test_demo_and_test_modes_never_touch_the_network(self):
        watcher = self.watcher()
        os.environ["LEDCONTROLLER_NO_DEVICE"] = "1"
        self.assertFalse(watcher.check_in_background())
        os.environ.pop("LEDCONTROLLER_NO_DEVICE")
        os.environ["LEDCONTROLLER_NO_UPDATE_CHECK"] = "1"
        self.assertFalse(watcher.check_in_background())

    def test_offline_is_silent_and_tried_again_next_time(self):
        watcher = self.watcher(error="Pas de connexion à GitHub.")
        self.assertTrue(watcher.check_in_background())
        time.sleep(0.2)
        QCoreApplication.processEvents()
        self.assertIsNone(watcher.available)
        self.assertEqual(self.state.last_update_check, 0.0)         # pas marqué comme vérifié : on réessaiera

    def test_being_up_to_date_shows_no_badge(self):
        watcher = self.watcher(listing(f"v{CURRENT}", "v1.0.0"))
        watcher.check_in_background()
        pump(lambda: self.state.known_latest != "")
        self.assertIsNone(watcher.available)
        self.assertEqual(self.state.known_latest, CURRENT)


class Window(Base):
    def dialog(self, releases, **kw):
        fake = FakeUpdater(releases, **kw)
        self.fake = fake
        self.quit_calls = []
        dialog = versions.VersionsDialog(self.window, self.sv, lambda: fake, quit_app=lambda: self.quit_calls.append(1))
        pump(lambda: dialog._cards)
        return dialog

    def test_one_card_per_release_with_the_right_button(self):
        dialog = self.dialog(listing("v9.0.0", f"v{CURRENT}", "v0.9.0"))
        self.assertEqual(list(dialog._cards), ["v9.0.0", f"v{CURRENT}", "v0.9.0"])
        self.assertEqual(dialog._cards["v9.0.0"].action.text(), "Mettre à jour")
        self.assertEqual(dialog._cards[f"v{CURRENT}"].action.text(), "Réinstaller")
        self.assertEqual(dialog._cards["v0.9.0"].action.text(), "Installer")
        self.assertIn("installée", dialog._cards[f"v{CURRENT}"].title.text())
        self.assertIn("dernière version", dialog._cards["v9.0.0"].title.text())
        self.assertIn("disponible", dialog.status.text())
        self.assertEqual(self.sv.updates.available, (9, 0, 0))

    def test_up_to_date_message(self):
        dialog = self.dialog(listing(f"v{CURRENT}"))
        self.assertEqual(dialog.status.text(), "Tu as la dernière version.")

    def test_a_release_without_a_file_cannot_be_installed(self):
        empty = updater.parse_releases(json.dumps([release("v9.0.0", [])]))
        dialog = self.dialog(empty)
        self.assertFalse(dialog._cards["v9.0.0"].action.isEnabled())

    def test_errors_are_shown_in_the_window(self):
        fake = FakeUpdater([], error="Aucune version publique trouvée (GitHub répond 404). Le dépôt est peut-être privé.")
        dialog = versions.VersionsDialog(self.window, self.sv, lambda: fake)
        self.assertTrue(pump(lambda: "Impossible" in dialog.status.text()))
        self.assertIn("privé", dialog.status.text())
        self.assertTrue(dialog.check.isEnabled())

    def test_notes_are_loaded_on_demand_in_the_ui_language(self):
        dialog = self.dialog(listing("v9.0.0"))
        card = dialog._cards["v9.0.0"]
        card.notes_button.click()
        self.assertTrue(pump(lambda: "Gras" in card.notes.text()))
        self.assertNotIn("<script", card.notes.text())
        self.assertIn("&lt;b&gt;html&lt;/b&gt;", card.notes.text())
        card.notes_button.click()
        self.assertTrue(card.notes.isHidden())

    def install(self, dialog, tag, confirm=True):
        with mock.patch.object(updater, "running_exe", return_value=self.exe), \
                mock.patch.object(updater, "relaunch") as relaunch, \
                mock.patch.object(versions.VersionsDialog, "_ask", return_value=confirm):
            dialog._cards[tag].action.click()
            pump(lambda: self.quit_calls or not dialog._busy)
        return relaunch

    def test_update_downloads_swaps_the_exe_restarts_and_quits(self):
        dialog = self.dialog(listing("v9.0.0", f"v{CURRENT}"))
        relaunch = self.install(dialog, "v9.0.0")
        self.assertEqual(self.fake.downloads, ["9.0.0"])
        self.assertEqual(self.exe.read_bytes(), b"MZ-9.0.0")
        self.assertEqual(Path(str(self.exe) + ".old").read_bytes(), b"MZ-current")
        relaunch.assert_called_once_with(self.exe)
        self.assertEqual(self.quit_calls, [1])

    def test_going_back_to_an_older_version_works_the_same_way(self):
        dialog = self.dialog(listing("v9.0.0", f"v{CURRENT}", "v0.9.0"))
        relaunch = self.install(dialog, "v0.9.0")
        self.assertEqual(self.exe.read_bytes(), b"MZ-0.9.0")
        relaunch.assert_called_once()
        self.assertEqual(self.quit_calls, [1])

    def test_nothing_happens_without_the_users_click_on_confirm(self):
        dialog = self.dialog(listing("v9.0.0"))
        relaunch = self.install(dialog, "v9.0.0", confirm=False)
        self.assertEqual(self.fake.downloads, [])
        self.assertEqual(self.exe.read_bytes(), b"MZ-current")
        relaunch.assert_not_called()
        self.assertEqual(self.quit_calls, [])

    def test_a_failed_verification_changes_nothing_and_says_why(self):
        dialog = self.dialog(listing("v9.0.0"))
        self.fake.error = "download"
        self.install(dialog, "v9.0.0")
        self.assertEqual(self.exe.read_bytes(), b"MZ-current")
        self.assertFalse(Path(str(self.exe) + ".old").exists())
        self.assertEqual(self.quit_calls, [])
        self.assertIn("somme de contrôle", dialog.status.text())
        self.assertTrue(dialog._cards["v9.0.0"].action.isEnabled())
        self.assertFalse(dialog._busy)

    def test_running_from_the_sources_explains_instead_of_installing(self):
        dialog = self.dialog(listing("v9.0.0"))
        with mock.patch.object(updater, "running_exe", return_value=None), \
                mock.patch.object(QMessageBox, "information") as info:
            dialog._cards["v9.0.0"].action.click()
        info.assert_called_once()
        self.assertEqual(self.fake.downloads, [])

    def test_a_read_only_folder_explains_and_never_asks_for_admin_rights(self):
        dialog = self.dialog(listing("v9.0.0"))
        with mock.patch.object(updater, "running_exe", return_value=self.exe), \
                mock.patch.object(updater, "can_write_next_to", return_value=False), \
                mock.patch.object(QMessageBox, "warning") as warn:
            dialog._cards["v9.0.0"].action.click()
        self.assertIn("administrateur", warn.call_args.args[2])
        self.assertEqual(self.fake.downloads, [])

    def test_manual_check_updates_the_stored_answer(self):
        dialog = self.dialog(listing("v9.0.0"))
        self.assertEqual(self.state.known_latest, "9.0.0")
        self.assertGreater(self.state.last_update_check, 0)


class WhatsNew(Base):
    def test_first_install_is_silent_and_remembered(self):
        with mock.patch.object(versions.WhatsNewDialog, "exec") as shown:
            self.assertFalse(versions.show_whats_new_if_needed(self.window, self.sv, lambda lang: "### x"))
        shown.assert_not_called()
        self.assertEqual(self.state.last_run_version, CURRENT)

    def test_shown_once_after_an_update_then_never_again(self):
        self.state.last_run_version = "1.0.0"
        with mock.patch.object(versions.WhatsNewDialog, "exec") as shown:
            self.assertTrue(versions.show_whats_new_if_needed(self.window, self.sv, lambda lang: "### x\n- y"))
            self.assertFalse(versions.show_whats_new_if_needed(self.window, self.sv, lambda lang: "### x\n- y"))
        self.assertEqual(shown.call_count, 1)
        self.assertEqual(self.state.last_run_version, CURRENT)

    def test_no_notes_no_window(self):
        self.state.last_run_version = "1.0.0"
        with mock.patch.object(versions.WhatsNewDialog, "exec") as shown:
            self.assertFalse(versions.show_whats_new_if_needed(self.window, self.sv, lambda lang: ""))
        shown.assert_not_called()

    def test_the_dialog_shows_the_notes(self):
        dialog = versions.WhatsNewDialog(self.window, "### Nouveau\n- **Gras**")
        self.assertTrue(dialog.windowTitle().startswith("Nouveautés"))
        self.assertIn("<b>Gras</b>", dialog.findChildren(versions.QScrollArea)[0].widget().text())


class InstallCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.exe = Path(self.tmp.name) / "LedController.exe"
        self.exe.write_bytes(b"MZ-current")
        self.out = Path(self.tmp.name) / "result.txt"

    def run_cli(self, version, fake=None, exe="default", restart=False):
        fake = fake or FakeUpdater(listing("v9.0.0", f"v{CURRENT}", "v0.9.0"))
        with mock.patch.object(updater, "running_exe", return_value=self.exe if exe == "default" else exe), \
                mock.patch.object(updater, "relaunch") as relaunch:
            code = cli.cmd_install_version(version, restart, str(self.out), lambda: fake)
        return code, relaunch

    def test_installs_an_older_version_without_any_window(self):
        code, relaunch = self.run_cli("0.9.0")
        self.assertEqual(code, 0)
        self.assertEqual(self.exe.read_bytes(), b"MZ-0.9.0")
        relaunch.assert_not_called()
        self.assertTrue(self.out.read_text(encoding="utf-8").startswith("ok :"))

    def test_restarts_unless_told_not_to(self):
        code, relaunch = self.run_cli("9.0.0", restart=True)
        self.assertEqual(code, 0)
        relaunch.assert_called_once_with(self.exe)

    def test_unknown_or_invalid_versions_fail_cleanly(self):
        code, _ = self.run_cli("7.7.7")
        self.assertEqual(code, 1)
        self.assertIn("pas publiée", self.out.read_text(encoding="utf-8"))
        self.assertEqual(self.exe.read_bytes(), b"MZ-current")
        code, _ = self.run_cli("abc")
        self.assertEqual(code, 2)

    def test_a_failed_check_leaves_the_exe_alone(self):
        fake = FakeUpdater(listing("v9.0.0"))
        fake.error = "download"
        fake.list_releases = lambda: fake.releases
        code, _ = self.run_cli("9.0.0", fake)
        self.assertEqual(code, 1)
        self.assertEqual(self.exe.read_bytes(), b"MZ-current")

    def test_from_the_sources_there_is_nothing_to_replace(self):
        code, _ = self.run_cli("9.0.0", exe=None)
        self.assertEqual(code, 1)

    def test_parser_knows_the_new_flags(self):
        args = cli.build_parser().parse_args(["--install-version", "1.2.3", "--no-restart", "--out", "r.txt"])
        self.assertEqual((args.install_version, args.no_restart, args.out), ("1.2.3", True, "r.txt"))
        args = cli.build_parser().parse_args(["--gui", "--wait-pid", "42", "--updated"])
        self.assertEqual((args.wait_pid, args.updated), (42, True))


if __name__ == "__main__":
    unittest.main()
