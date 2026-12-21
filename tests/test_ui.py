import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LEDCONTROLLER_NO_DEVICE"] = "1"

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from ambilight import checks, layout  # noqa: E402
from ambilight.appstate import AppState  # noqa: E402
from ambilight.config import Settings  # noqa: E402
from ambilight.hardware import ControllerInfo  # noqa: E402
from ambilight.controller import Controller, Status  # noqa: E402
from ambilight.modes import MODE_BY_ID  # noqa: E402
from ambilight.ui import theme  # noqa: E402
from ambilight.ui.appicon import make_icon  # noqa: E402
from ambilight.ui.services import Services  # noqa: E402
from ambilight.ui.window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


class UiTests(unittest.TestCase):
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
        self.modes = self.window.pages["modes"]

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)    # sinon les fenêtres s'accumulent et tout ralentit
        self._home.cleanup()
        os.environ.pop("LEDCONTROLLER_HOME", None)

    def test_clicking_a_mode_selects_it_and_powers_on(self):
        self.assertFalse(self.controller.power)
        self.modes.cards["rainbow"].click()
        self.assertEqual(self.state.mode, "rainbow")
        self.assertEqual(self.controller.mode_id, "rainbow")
        self.assertTrue(self.controller.power)
        self.assertEqual(self.modes.settings_title.text(), "Réglages · Arc-en-ciel")

    def test_every_mode_builds_its_settings_panel(self):
        for mode_id, card in self.modes.cards.items():
            card.click()
            expected = [p for p in MODE_BY_ID[mode_id].params if not p.expert]
            self.assertEqual(len(self.modes.panel.controls), len(expected), mode_id)

    def test_moving_a_slider_changes_the_live_params(self):
        self.modes.cards["rainbow"].click()
        _, slider = self.modes.panel.controls["speed"]
        slider.slider.setValue(slider.slider.maximum())
        self.assertAlmostEqual(self.state.modes["rainbow"]["speed"], 1.0, places=2)

    def test_choice_with_presets_updates_other_controls(self):
        self.modes.cards["ambilight"].click()
        _, preset = self.modes.panel.controls["preset"]
        preset.changed.emit("game")
        self.assertEqual(self.state.modes["ambilight"]["smoothing"], 0.15)
        _, smoothing = self.modes.panel.controls["smoothing"]
        self.assertAlmostEqual(smoothing.value(), 0.15, places=2)

    def test_conditional_rows_follow_their_toggle(self):
        self.modes.cards["gradient"].click()
        rows = {p.key: row for p, row in self.modes.panel.rows}
        self.assertFalse(rows["speed"].isHidden())
        _, toggle = self.modes.panel.controls["animated"]
        toggle.toggledByUser.emit(False)
        self.assertTrue(rows["speed"].isHidden())

    def test_expert_mode_reveals_expert_params(self):
        self.modes.cards["ambilight"].click()
        before = len(self.modes.panel.controls)
        self.sv.set_expert(True)
        self.assertGreater(len(self.modes.panel.controls), before)

    def test_brightness_slider_reaches_the_controller(self):
        self.modes.brightness.slider.setValue(500)
        self.assertAlmostEqual(self.controller.brightness, 0.5, places=2)
        self.assertAlmostEqual(self.state.brightness, 0.5, places=2)

    def test_hardware_page_edits_the_strip_and_refuses_an_empty_one(self):
        hw = self.window.pages["hardware"]
        hw.steppers["top"].plus.click()
        self.assertEqual(self.settings.leds_top, 30)                      # 29 par défaut
        for side in ("top", "right", "bottom"):
            self.settings.__dict__[f"leds_{side}"] = 0
        self.settings.leds_left = 1
        hw._sync_all()
        hw.steppers["left"].minus.click()                    # ce serait 0 LED au total
        self.assertEqual(self.settings.leds_left, 1)
        self.assertEqual(hw.steppers["left"].value(), 1)

    def test_start_corner_and_direction_rewrite_the_strip_order(self):
        hw = self.window.pages["hardware"]
        hw.corner.changed.emit("bottom-left")
        hw.direction.changed.emit(False)
        self.assertEqual(layout.describe_start(self.settings), ("bottom-left", False))

    def test_theme_switch_changes_the_palette(self):
        self.sv.state.theme = "light"
        palette = theme.pick("light", system_is_dark=True)
        self.assertFalse(palette.dark)
        self.assertTrue(theme.pick("dark", system_is_dark=False).dark)
        self.assertEqual(theme.pick("system", True), theme.MIDNIGHT)
        self.assertEqual(theme.pick("system", False), theme.SNOW)
        self.assertEqual(theme.pick("vice", True), theme.VICE)
        self.assertTrue(theme.VICE.blue_rail and not theme.SNOW.blue_rail and not theme.MIDNIGHT.blue_rail)

    def test_old_theme_choices_move_to_vice_city(self):
        import json
        import tempfile
        from pathlib import Path

        from ambilight.appstate import AppState
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.json"
            path.write_text(json.dumps({"schema": 3, "theme": "dark"}), encoding="utf-8")
            self.assertEqual(AppState.load(path).theme, "vice")
            path.write_text(json.dumps({"schema": 4, "theme": "dark"}), encoding="utf-8")
            self.assertEqual(AppState.load(path).theme, "dark")

    def test_navigation_shows_each_page(self):
        for key in ("modes", "hardware", "system", "checks", "about"):
            self.window.show_page(key)
            self.assertIs(self.window.stack.currentWidget(), self.window.pages[key])

    def test_color_buttons_behave_like_switches_and_stay_on(self):
        hw = self.window.pages["hardware"]
        hw.test_buttons["red"].click()
        self.assertTrue(self.controller.testing)
        self.assertEqual((self.controller.test.kind, self.controller.test.color), ("solid", (255, 0, 0)))
        self.assertTrue(hw.test_buttons["red"].isChecked())
        hw.test_buttons["blue"].click()                                # un autre bouton remplace la couleur
        self.assertEqual(self.controller.test.color, (0, 0, 255))
        self.assertFalse(hw.test_buttons["red"].isChecked())
        hw.test_buttons["blue"].click()                                # recliquer l'éteint
        self.assertFalse(self.controller.testing)
        self.assertFalse(hw.test_buttons["blue"].isChecked())

    def test_marker_follows_the_stepper_and_any_mode_choice_ends_the_test(self):
        hw = self.window.pages["hardware"]
        hw.marker_index.set_value(5)
        hw.test_buttons["marker"].click()
        self.assertEqual((self.controller.test.kind, self.controller.test.index), ("marker", 5))
        hw.marker_index.plus.click()
        self.assertEqual(self.controller.test.index, 6)
        self.modes.cards["rainbow"].click()
        self.assertFalse(self.controller.testing)
        hw._sync_tests()
        self.assertFalse(hw.test_buttons["marker"].isChecked())

    def test_a_long_status_message_wraps_instead_of_pushing_the_page_wider(self):
        from ambilight.controller import HUNG_MESSAGE
        page = self.window.pages["modes"]
        self.window.resize(1180, 780)
        self.window.show_page("modes")
        QApplication.processEvents()
        self.controller.status.connected, self.controller.status.device = False, ""
        self.controller.status.message = HUNG_MESSAGE
        page._tick()
        QApplication.processEvents()
        self.assertTrue(page.status_text.wordWrap())
        scroll_area = page.parentWidget()
        while scroll_area is not None and not hasattr(scroll_area, "viewport"):
            scroll_area = scroll_area.parentWidget()
        limit = scroll_area.viewport().width() if scroll_area is not None else self.window.width()
        self.assertLessEqual(page.minimumSizeHint().width(), limit)

    def test_stop_button_ends_a_test(self):
        hw = self.window.pages["hardware"]
        hw.test_buttons["chase"].click()
        self.assertTrue(self.controller.testing)
        hw._stop_test()
        self.assertFalse(self.controller.testing)

    def test_first_contact_sets_the_strip_from_the_controller_and_dx_light(self):
        dx = Path(self._home.name) / "dx.json"
        dx.write_text(json.dumps({"devices": [{"id": "000603", "type": "hid", "lampsAmount": 63, "edgeNumber": 3,
                                               "installationMethod": 1, "wireMap": "RGB", "displaySize": 27}]}),
                      encoding="utf-8")
        os.environ["LEDCONTROLLER_DXLIGHT_CONFIG"] = str(dx)
        self.addCleanup(os.environ.pop, "LEDCONTROLLER_DXLIGHT_CONFIG", None)
        self.settings.leds_top = 9
        self.settings.leds_right = self.settings.leds_bottom = self.settings.leds_left = 0     # l'état de départ cassé
        notices = []
        self.sv.notice.connect(notices.append)
        self.controller.info = ControllerInfo("000603", 27, 63, "x", (1, 8, 2))
        self.sv._on_info(self.controller.info)
        s = self.settings
        self.assertEqual((s.leds_top, s.leds_right, s.leds_bottom, s.leds_left), (29, 17, 0, 17))
        self.assertTrue(self.state.hardware_detected)
        self.assertTrue(any("63 LED" in n for n in notices))
        self.assertIn("63 LED", self.window.pages["hardware"].device_row.desc.text())
        s.leds_top = 30                                                # l'utilisateur ajuste ensuite : on ne l'écrase plus
        self.sv._on_info(self.controller.info)
        self.assertEqual(s.leds_top, 30)

    def test_detect_button_reapplies_on_demand_and_says_so_when_nothing_answers(self):
        hw = self.window.pages["hardware"]
        notices = []
        self.sv.notice.connect(notices.append)
        os.environ["LEDCONTROLLER_DXLIGHT_CONFIG"] = str(Path(self._home.name) / "absent.json")
        self.addCleanup(os.environ.pop, "LEDCONTROLLER_DXLIGHT_CONFIG", None)
        self.assertFalse(self.sv.detect_hardware())
        self.assertTrue(any("n'a pas répondu" in n for n in notices))
        self.controller.info = ControllerInfo("000603", 27, 50, "x", (1, 8, 2))
        hw.detect_btn.click()
        self.assertEqual(self.settings.total_leds, 50)

    def test_refused_settings_are_announced_instead_of_failing_silently(self):
        notices = []
        self.sv.notice.connect(notices.append)
        self.assertFalse(self.sv.update_settings(leds_top=0, leds_right=0, leds_bottom=0, leds_left=0))
        self.assertTrue(notices)
        self.window.show_toast(notices[0])
        self.assertEqual(self.window.toast.text(), notices[0])
        self.assertIs(self.window.toast.parent(), self.window)

    def test_layout_changes_keep_the_usb_link_but_link_changes_reconnect(self):
        calls = []
        self.controller.apply_hardware = lambda reconnect=True: calls.append(reconnect)
        self.sv.update_settings(leds_top=31)
        self.sv.update_settings(frame_format="sections")
        self.assertEqual(calls, [False, True])

    def visible_stray_windows(self):
        """Fenêtres de premier niveau visibles alors que la fenêtre principale n'est pas affichée."""
        return [w for w in QApplication.topLevelWidgets() if w.isVisible() and w is not self.window]

    def test_building_the_ui_never_flashes_stray_windows(self):
        """Un widget sans parent sur lequel on appelle show/setVisible(True) devient une vraie fenêtre :
        c'était le « clignotement de 100 applications » au démarrage."""
        shown = []
        original = QWidget.setVisible

        def spy(widget, visible):
            if visible and widget.parent() is None and not isinstance(widget, MainWindow):
                shown.append(type(widget).__name__)
            return original(widget, visible)

        QWidget.setVisible = spy
        try:
            window = MainWindow(self.sv, hotkeys_registered=lambda: True)
            for key in ("modes", "hardware", "system", "checks", "about"):
                window.show_page(key)
            window.pages["checks"].refresh()
            for card in window.pages["modes"].cards.values():
                card.click()
            self.sv.set_expert(True)
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        finally:
            QWidget.setVisible = original
        self.assertEqual(shown, [])
        self.assertEqual(self.visible_stray_windows(), [])

    def test_icon_has_several_sizes(self):
        self.assertGreaterEqual(len(make_icon().availableSizes()), 5)


class ChecksTests(unittest.TestCase):
    def run_checks(self, status, dx=(), startup="off", monitors=None, hotkeys=(True, True), settings=None, info=None):
        monitors = monitors if monitors is not None else [
            {"width": 4480, "height": 1440}, {"width": 2560, "height": 1440, "is_primary": True}]
        return {c.key: c for c in checks.run_checks(
            settings or Settings().validate(), status, hotkeys[0], hotkeys[1], monitors,
            dx_fn=lambda: list(dx), startup_fn=lambda: startup, info=info)}

    def test_all_good(self):
        info = ControllerInfo("000603", 27, 63, "x", (1, 8, 2))
        got = self.run_checks(Status(connected=True, device="HID 1A86:FE07"), startup="ok", info=info)
        self.assertEqual({k: c.level for k, c in got.items() if k != "data"},
                         {"device": "ok", "leds": "ok", "dx": "ok", "startup": "ok", "screen": "ok", "hotkeys": "ok"})
        self.assertIn("2560×1440", got["screen"].detail)

    def test_dx_light_running_is_flagged_with_a_fix(self):
        got = self.run_checks(Status(connected=False), dx=[(10, "DX Light.exe")])
        self.assertEqual(got["dx"].level, "danger")
        self.assertEqual(got["dx"].action, "close_dx")
        self.assertEqual(got["device"].level, "danger")

    def test_stale_startup_entry_can_be_fixed(self):
        got = self.run_checks(Status(connected=True, device="x"), startup="stale")
        self.assertEqual((got["startup"].level, got["startup"].action), ("warn", "fix_startup"))

    def test_missing_screen_and_hotkey_conflict(self):
        s = Settings(monitor=5).validate()
        got = self.run_checks(Status(connected=True, device="x"), settings=s, hotkeys=(True, False))
        self.assertEqual(got["screen"].level, "danger")
        self.assertEqual(got["hotkeys"].level, "warn")

    def test_wrong_led_count_is_flagged_with_a_fix(self):
        info = ControllerInfo("000603", 27, 63, "x", (1, 8, 2))
        got = self.run_checks(Status(connected=True, device="x"), info=info, settings=Settings(leds_top=9, leds_right=0,
                              leds_bottom=0, leds_left=0).validate())
        self.assertEqual((got["leds"].level, got["leds"].action), ("warn", "detect"))
        self.assertIn("63", got["leds"].detail)

    def test_demo_mode_is_not_an_error(self):
        got = self.run_checks(Status(connected=False, device="mode démo (aucun matériel)"))
        self.assertEqual(got["device"].level, "info")


if __name__ == "__main__":
    unittest.main()
