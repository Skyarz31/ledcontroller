"""Langues : les mêmes que Quai, chaque texte de l'app traduit partout, gabarits intacts, interface qui suit."""
import json
import os
import re
import string
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["LEDCONTROLLER_NO_DEVICE"] = "1"

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

from ambilight import i18n  # noqa: E402
from ambilight.appstate import AppState  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import i18n_keys  # noqa: E402

app = QApplication.instance() or QApplication([])

QUAI_LANGUAGES = ["en", "fr", "es", "pt-BR", "de", "it", "ru", "pl", "tr", "ko", "zh-Hans", "zh-Hant"]
KEYS = i18n_keys.keys()


def fields(text: str) -> list[str]:
    """Les champs {} d'un gabarit, sans leur numéro (« {1:.0f} » -> « :.0f »), dans l'ordre des arguments."""
    out = []
    auto = 0
    for _, name, spec, _ in string.Formatter().parse(text):
        if name is None:
            continue
        index = int(name) if name.isdigit() else auto
        auto += 1
        out.append((index, spec or ""))
    return [spec for _, spec in sorted(out)]


class Locales(unittest.TestCase):
    def test_the_languages_are_the_ones_of_quai(self):
        self.assertEqual(list(i18n.CODES), QUAI_LANGUAGES)
        self.assertEqual(dict(i18n.LANGUAGES)["zh-Hant"], "繁體中文")

    def test_there_is_a_file_for_every_language_but_french(self):
        files = sorted(p.stem for p in i18n.locales_dir().glob("*.json"))
        self.assertEqual(files, sorted(c for c in QUAI_LANGUAGES if c != "fr"))

    def test_the_text_finder_sees_the_app(self):
        self.assertGreater(len(KEYS), 300)
        for text in ("Modes", "Matériel", "Lancer la calibration", "Arc-en-ciel", "Scènes sombres", "Langue"):
            self.assertIn(text, KEYS)

    def test_every_text_is_translated_in_every_language(self):
        for code in i18n.CODES:
            if code == "fr":
                continue
            with self.subTest(code=code):
                table = i18n.load(code)
                missing = [k for k in KEYS if k not in table]
                self.assertEqual(missing, [], f"{code} : python tools/i18n_keys.py --missing")
                stale = [k for k in table if k not in KEYS]
                self.assertEqual(stale, [], f"{code} : textes qui n'existent plus dans le code")
                empty = [k for k, v in table.items() if not v.strip()]
                self.assertEqual(empty, [])

    def test_templates_keep_their_values(self):
        for code in i18n.CODES:
            if code == "fr":
                continue
            table = i18n.load(code)
            for key in KEYS:
                if "{" not in key:
                    continue
                with self.subTest(code=code, key=key):
                    self.assertEqual(fields(table[key]), fields(key))
                    args = [1.5] * len(fields(key))
                    table[key].format(*args)          # pas de mélange {} / {0}, pas d'accolade orpheline

    def test_date_patterns_still_format(self):
        pattern = "%d/%m/%Y à %H:%M"
        for code in i18n.CODES:
            if code == "fr":
                continue
            text = i18n.load(code)[pattern]
            with self.subTest(code=code):
                self.assertEqual(sorted(re.findall(r"%[a-zA-Z]", text)), sorted(re.findall(r"%[a-zA-Z]", pattern)))
                self.assertIn("2026", time.strftime(text, time.localtime(1_790_000_000)))

    def test_locale_files_are_plain_utf8_json(self):
        for path in i18n.locales_dir().glob("*.json"):
            with self.subTest(path=path.name):
                self.assertIsInstance(json.loads(path.read_text(encoding="utf-8")), dict)


class Choosing(unittest.TestCase):
    def tearDown(self):
        i18n.init("fr")

    def test_windows_cultures_map_like_quai(self):
        cases = {"fr-FR": "fr", "fr-CA": "fr", "en-US": "en", "de-AT": "de", "pt-PT": "pt-BR", "pt-BR": "pt-BR",
                 "zh-CN": "zh-Hans", "zh-SG": "zh-Hans", "zh-TW": "zh-Hant", "zh-HK": "zh-Hant", "zh-Hant-MO": "zh-Hant",
                 "ko-KR": "ko", "tr-TR": "tr", "ja-JP": "en", "nl-NL": "en", "": "en"}
        for culture, code in cases.items():
            with self.subTest(culture=culture):
                self.assertEqual(i18n.resolve("auto", culture), code)

    def test_a_chosen_language_wins_over_windows(self):
        self.assertEqual(i18n.resolve("de", "fr-FR"), "de")
        self.assertEqual(i18n.resolve("zh-hant", "fr-FR"), "zh-Hant")
        self.assertEqual(i18n.resolve("xx", "fr-FR"), "en")

    def test_tr_translates_formats_and_falls_back(self):
        self.assertEqual(i18n.init("en"), "en")
        self.assertEqual(i18n.tr("Modes"), "Modes")
        self.assertEqual(i18n.tr("Lancer la calibration"), "Start the calibration")
        self.assertEqual(i18n.tr("Étape {} sur {}", 2, 9), "Step 2 of 9")
        self.assertEqual(i18n.tr("un texte que personne n'a traduit"), "un texte que personne n'a traduit")
        self.assertEqual(i18n.decimal("1.5 Mo"), "1.5 Mo")
        i18n.init("de")
        self.assertEqual(i18n.decimal("1.5"), "1,5")
        i18n.init("fr")
        self.assertEqual(i18n.tr("Lancer la calibration"), "Lancer la calibration")

    def test_reordered_values_land_in_the_right_place(self):
        i18n.init("tr")
        text = i18n.tr("La capture ne lit pas la couleur affichée : {} donne {} au lieu de {}. {}", "Rouge", "(1, 2, 3)",
                       "(255, 0, 0)", "")
        self.assertLess(text.index("(255, 0, 0)"), text.index("(1, 2, 3)"))

    def test_a_broken_translation_falls_back_to_french(self):
        i18n.init("en")
        i18n._table["Version {}"] = "Version {} {}"          # gabarit cassé
        self.assertEqual(i18n.tr("Version {}", "1.2.4"), "Version 1.2.4")

    def test_the_setting_is_saved_and_cleaned(self):
        with tempfile.TemporaryDirectory() as home:
            os.environ["LEDCONTROLLER_HOME"] = home
            try:
                state = AppState()
                state.language = "pt-BR"
                state.save()
                self.assertEqual(AppState.load().language, "pt-BR")
                self.assertEqual(AppState().language, "auto")
                state.language = "klingon"
                state.save()
                self.assertEqual(AppState.load().language, "auto")
            finally:
                os.environ.pop("LEDCONTROLLER_HOME", None)


class Interface(unittest.TestCase):
    def build(self, language: str):
        from ambilight.config import Settings
        from ambilight.controller import Controller
        from ambilight.ui.services import Services
        from ambilight.ui.window import MainWindow
        i18n.init(language)
        self._home = tempfile.TemporaryDirectory()
        os.environ["LEDCONTROLLER_HOME"] = self._home.name
        settings = Settings().validate()
        state = AppState()
        self.sv = Services(settings, state, Controller(settings, state.modes, state.mode))
        self.window = MainWindow(self.sv, hotkeys_registered=lambda: True)
        return self.window

    def tearDown(self):
        i18n.init("fr")
        if hasattr(self, "window"):
            self.window.close()
            self.window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self._home.cleanup()
            os.environ.pop("LEDCONTROLLER_HOME", None)

    def texts(self) -> set[str]:
        return {w.text() for w in self.window.findChildren(QLabel)}

    def test_the_whole_window_follows_the_language(self):
        for code, expected in (("en", "Choose what your LEDs do."), ("de", "Wähle, was deine LEDs tun."),
                               ("zh-Hans", "选择你的灯珠要做什么。")):
            with self.subTest(code=code):
                self.build(code)
                labels = self.texts()
                self.assertIn(expected, labels)
                self.assertNotIn("Choisis ce que font tes LED.", labels)
                self.tearDown()
                del self.window

    def test_no_french_is_left_on_the_english_pages(self):
        window = self.build("en")
        french = re.compile(r"[éèêàùç]|\b(les|des|une|est|pour|avec|sur)\b", re.IGNORECASE)
        allowed = {"Français"}
        self.assertGreater(len(window.pages), 3)
        for page in window.pages.values():
            for label in page.findChildren(QLabel):
                text = re.sub(r"<[^>]+>", "", label.text())
                if text and text not in allowed:
                    self.assertIsNone(french.search(text), text)

    def choose(self, code: str, answer: str | None):
        """Choisit une langue ; `answer` = bouton cliqué dans la question (None : aucune question attendue)."""
        asked, restarts, notices = [], [], []
        self.sv.restart_requested.connect(lambda: restarts.append(True))
        self.sv.notice.connect(notices.append)

        def clicked(box):
            asked.append(box.text())
            return next(b for b in box.buttons() if b.text() == answer)
        combo = self.window.pages["system"].language
        with mock.patch.object(QMessageBox, "exec", lambda box: 0), \
                mock.patch.object(QMessageBox, "clickedButton", clicked):
            combo.setCurrentIndex(combo.findData(code))
        return asked, restarts, notices

    def test_the_language_row_lists_quai_languages(self):
        combo = self.build("fr").pages["system"].language
        self.assertEqual(combo.count(), 1 + len(QUAI_LANGUAGES))
        self.assertEqual(combo.currentData(), "auto")

    def test_a_new_language_offers_to_restart_at_once(self):
        self.build("fr")
        asked, restarts, notices = self.choose("ko", "Redémarrer maintenant")
        self.assertEqual(asked, ["La nouvelle langue s'affichera au redémarrage de l'app. Redémarrer maintenant ?"])
        self.assertEqual(restarts, [True])
        self.assertEqual(AppState.load().language, "ko")          # enregistrée avant le redémarrage
        self.assertEqual(i18n.current, "fr")

    def test_later_keeps_the_app_running_and_says_when_it_applies(self):
        self.build("fr")
        asked, restarts, notices = self.choose("de", "Plus tard")
        self.assertEqual(len(asked), 1)
        self.assertEqual(restarts, [])
        self.assertIn("Langue enregistrée : elle s'appliquera au prochain démarrage de l'app.", notices)
        self.assertEqual(AppState.load().language, "de")

    def test_the_language_already_shown_needs_no_restart(self):
        self.build("fr")
        asked, restarts, _ = self.choose("fr", None)
        self.assertEqual((asked, restarts), ([], []))
        self.assertEqual(self.sv.state.language, "fr")

    def test_the_app_restarts_itself_and_quits(self):
        from ambilight import updater
        from ambilight.ui.app import Application
        fake = mock.Mock()
        with mock.patch.object(updater, "relaunch") as relaunch:
            Application.restart(fake)
        relaunch.assert_called_once_with(updated=False)
        fake.sv.flush.assert_called_once()
        fake.app.quit.assert_called_once()

    def test_a_failed_restart_keeps_the_app_open(self):
        from ambilight import updater
        from ambilight.ui.app import Application
        fake = mock.Mock()
        with mock.patch.object(updater, "relaunch", side_effect=OSError("refusé")):
            Application.restart(fake)
        fake.app.quit.assert_not_called()
        fake.sv.notice.emit.assert_called_once_with("Redémarrage impossible : refusé")

    def test_the_relaunch_waits_for_this_process_and_opens_the_window(self):
        from ambilight import updater
        with mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.relaunch(updated=False)
            command = popen.call_args[0][0]
            self.assertIn("--gui", command)
            self.assertEqual(command[command.index("--wait-pid") + 1], str(os.getpid()))
            self.assertNotIn("--updated", command)
            self.assertTrue(command[-3:] == ["--gui", "--wait-pid", str(os.getpid())])
            updater.relaunch("C:/x/LedController.exe")
            self.assertEqual(popen.call_args[0][0][0], "C:/x/LedController.exe")
            self.assertIn("--updated", popen.call_args[0][0])

if __name__ == "__main__":
    unittest.main()
