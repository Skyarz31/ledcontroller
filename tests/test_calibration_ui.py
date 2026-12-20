"""Assistant de calibration : parcours, réglages en direct, mesure (faux écran), annulation, branchement dans l'appli."""
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LEDCONTROLLER_NO_DEVICE"] = "1"

import numpy as np  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ambilight import calibration as cal  # noqa: E402
from ambilight.capture import ScreenSampler  # noqa: E402
from ambilight.ui import calibration as ui  # noqa: E402
from tests import test_versions_ui as base  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeScreen:
    """Un écran de 320×180 qui montre la couleur de la mire (éventuellement déformée par `tint`)."""

    def __init__(self, window, tint=(1.0, 1.0, 1.0)):
        self.window, self.tint, self.calls = window, tint, 0

    def factory(self):
        def grab(region):
            self.calls += 1
            color = np.clip(np.array(self.window._color) * np.array(self.tint), 0, 255).astype(np.uint8)
            frame = np.empty((180, 320, 4), dtype=np.uint8)
            frame[..., 0], frame[..., 1], frame[..., 2], frame[..., 3] = color[2], color[1], color[0], 255
            return frame
        return ScreenSampler(self.window.sv.settings, grab, (320, 180))


class Wizard(base.Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(ui, "SETTLE", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.win = ui.CalibrationWindow(self.sv, windowed=True)
        self.win._factory = FakeScreen(self.win).factory           # jamais le vrai écran dans les tests
        self.win.open()

    def tearDown(self):
        self.win.finish(False)
        self.win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        super().tearDown()

    def go(self, step_id):
        self.win._go([s.id for s in cal.STEPS].index(step_id))
        return self.win.step

    def slide(self, key, value):
        slider = self.win.controls[key]
        slider.set_value(value)
        slider.changed.emit(value)

    def measure(self, tint=(1.0, 1.0, 1.0), sampler_factory=None):
        self.go("measure")
        self.win._factory = sampler_factory or FakeScreen(self.win, tint).factory
        self.win._start_measure()
        for _ in range(40):
            if self.win._m is None:
                break
            self.win._measure_tick(1.0)
        return self.win.report


class Walkthrough(Wizard):
    def test_every_step_builds_with_its_controls_and_a_working_next_button(self):
        seen = []
        for i, step in enumerate(cal.STEPS):
            self.assertEqual(self.win.index, i)
            self.assertEqual(self.win.title.text(), step.title)
            self.assertEqual(self.win.counter.text(), f"Étape {i + 1} sur {len(cal.STEPS)}")
            self.assertEqual(self.win.rows_layout.count(), len(step.controls) if step.controls else 0)
            seen.append(step.id)
            while self.win._m is not None:                              # la mesure bloque « Suivant » tant qu'elle tourne
                self.assertFalse(self.win.next_btn.isEnabled())
                self.win._measure_tick(1.0)
            if i < len(cal.STEPS) - 1:
                self.win.next_btn.click()
        self.assertEqual(seen, [s.id for s in cal.STEPS])
        self.assertEqual(self.win.next_btn.text(), "Garder ces réglages")

    def test_previous_is_disabled_on_the_first_step_only(self):
        self.assertFalse(self.win.back_btn.isEnabled())
        self.win.next_btn.click()
        self.assertTrue(self.win.back_btn.isEnabled())
        self.win.back_btn.click()
        self.assertEqual(self.win.index, 0)

    def test_the_window_covers_the_screen_and_the_panel_stays_centred(self):
        self.assertEqual((self.win.width(), self.win.height()), (1280, 720))
        panel = self.win.panel.geometry()
        self.assertAlmostEqual(panel.center().x(), 640, delta=2)
        self.assertAlmostEqual(panel.center().y(), 360, delta=3)

    def test_the_wizard_paints_every_step_without_error(self):
        for step in cal.STEPS:
            self.go(step.id)
            self.win._tick()
            image = self.win.grab()
            self.assertFalse(image.isNull(), step.id)

    def test_keyboard_navigation(self):
        self.win.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(self.win.index, 1)
        self.win.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(self.win.index, 0)


class Patterns(Wizard):
    def test_colours_step_lights_the_leds_with_the_swatch_and_cycles(self):
        self.go("colors")
        c = self.sv.controller
        self.assertEqual((c.test.kind, c.test.color), ("solid", (255, 0, 0)))
        self.assertEqual(self.win.pill.text(), "À l'écran : Rouge")
        self.win._t = self.win.step.period * 1.2
        self.win._tick()
        self.assertEqual((c.test.kind, c.test.color), ("solid", (0, 255, 0)))
        self.assertEqual(self.win.pill.text(), "À l'écran : Vert")
        self.win._t = self.win.step.period * 3.1
        self.win._tick()
        self.assertEqual(c.test.color, (255, 255, 255))
        self.win._t = self.win.step.period * 4.1                       # et on reboucle
        self.win._tick()
        self.assertEqual(c.test.color, (255, 0, 0))

    def test_the_screen_colour_fades_towards_the_swatch(self):
        self.go("white")
        self.assertEqual(self.win._color, [255.0, 255.0, 255.0])
        self.win._t = self.win.step.period * 2.1                       # gris moyen
        self.win._tick()
        self.assertEqual(self.win._target, (128, 128, 128))
        self.assertGreater(self.win._color[0], 128.0)                  # le fondu a commencé mais n'est pas fini
        for _ in range(25):
            self.win._last -= 0.05
            self.win._tick()
        self.assertAlmostEqual(self.win._color[0], 128.0, delta=1.0)

    def test_the_speed_step_switches_instantly(self):
        self.go("speed")
        self.win._t = self.win.step.period * 1.1
        self.win._tick()
        self.assertEqual(self.win._color, [255.0, 255.0, 255.0])

    def test_capture_steps_run_the_real_ambilight_and_stop_any_test(self):
        self.go("colors")
        self.assertTrue(self.sv.controller.testing)
        self.go("black")
        self.assertFalse(self.sv.controller.testing)
        self.assertEqual(self.sv.controller.mode_id, "ambilight")
        self.assertTrue(self.sv.controller.power)

    def test_layout_step_runs_the_chase(self):
        self.go("layout")
        self.assertEqual(self.sv.controller.test.kind, "chase")
        self.assertEqual(self.win.rows_layout.count(), 2)

    def test_count_step_lights_each_side_in_turn_with_its_own_range(self):
        self.go("count")
        ranges = cal.side_ranges(self.sv.settings)
        lit = []
        for k in range(3):
            self.win._t = self.win.step.period * (k + 0.2)
            self.win._tick()
            t = self.sv.controller.test
            lit.append((t.kind, t.index, t.count, t.color))
        self.assertEqual(lit, [("range", ranges[side][0], ranges[side][1], cal.BLUE) for side in ("top", "right", "left")])
        self.assertIn("Haut : 29 LED", self.win._items()[0][0])

    def test_black_step_goes_through_dark_greys(self):
        self.go("black")
        names = [name for name, _ in self.win._items()]
        self.assertEqual(names[0], "Noir")
        self.assertEqual(len(names), 5)


class Controls(Wizard):
    def test_sliders_change_the_live_ambilight_settings(self):
        self.go("colors2")
        self.slide("saturation", 2.4)
        self.slide("vivid", 0.9)
        self.assertEqual(self.state.modes["ambilight"]["saturation"], 2.4)
        self.assertEqual(self.state.modes["ambilight"]["vivid"], 0.9)
        self.go("white")
        self.slide("wb_b", 0.8)
        self.assertEqual(self.state.modes["ambilight"]["wb_b"], 0.8)
        self.go("black")
        self.slide("black_below", 18.0)
        self.assertEqual(self.state.modes["ambilight"]["black_below"], 18.0)
        self.go("speed")
        self.slide("smoothing", 0.2)
        self.slide("reactivity", 0.95)
        self.assertEqual(self.state.modes["ambilight"]["reactivity"], 0.95)
        self.go("grays")
        self.slide("gamma", 1.4)
        self.slide("brightness", 0.6)
        self.assertEqual(self.state.modes["ambilight"]["gamma"], 1.4)
        self.assertAlmostEqual(self.state.brightness, 0.6, places=2)

    def test_sliders_start_at_the_current_values(self):
        self.state.set_param("ambilight", "saturation", 2.0)
        self.go("colors2")
        self.assertAlmostEqual(self.win.controls["saturation"].value(), 2.0, places=2)

    def test_colour_order_updates_the_hardware_settings_and_keeps_the_test(self):
        self.go("colors")
        combo = self.win.controls["order"]
        combo.setCurrentIndex(combo.findData("GRB"))
        self.assertEqual(self.settings.color_order, "GRB")
        self.assertTrue(self.sv.controller.testing)

    def test_corner_and_direction_change_the_strip_layout(self):
        self.go("layout")
        corner, direction = self.win.controls["corner"], self.win.controls["direction"]
        self.assertEqual(corner.currentData(), "bottom-right")           # le réglage par défaut : bas droite, antihoraire
        self.assertFalse(direction.value())
        corner.setCurrentIndex(corner.findData("top-left"))
        direction.changed.emit(True)
        from ambilight import layout
        self.assertEqual(layout.describe_start(self.settings), ("top-left", True))

    def test_led_counts_apply_immediately_and_the_current_side_follows(self):
        self.go("count")
        self.win.controls["count_top"].changed.emit(30)
        self.assertEqual(self.settings.leds_top, 30)
        self.assertEqual(self.sv.controller.test.count, 30)             # le côté en cours (haut) a été redessiné
        self.assertIn("30 LED", self.win.pill.text())

    def test_a_refused_count_snaps_back(self):
        self.settings.leds_right = self.settings.leds_left = self.settings.leds_top = 0
        self.settings.leds_bottom = 5
        self.go("count")
        stepper = self.win.controls["count_bottom"]
        stepper.set_value(0)
        self.win._set_count("bottom", 0)                                 # total 0 : refusé
        self.assertEqual(self.settings.leds_bottom, 5)
        self.assertEqual(stepper.value(), 5)
        self.assertTrue(self.win.hint.text())


class Measurement(Wizard):
    def test_a_faithful_capture_is_green_and_every_colour_was_measured(self):
        report = self.measure()
        self.assertEqual([m.name for m in self.win.measures], [n for n, _ in cal.MEASURE_SWATCHES])
        self.assertTrue(all(m.error <= 1 for m in self.win.measures), [m for m in self.win.measures if m.error > 1])
        self.assertEqual(report[0].level, "ok")
        self.assertIn("fidèlement", self.win.report_label.text())
        self.assertTrue(self.win.next_btn.isEnabled())

    def test_a_yellowish_capture_is_caught(self):
        report = self.measure(tint=(1.0, 1.0, 0.82))
        self.assertIn(report[0].level, ("warn", "bad"))
        self.assertIn("Blanc", report[0].text)
        self.assertTrue(any(m.name == "Blanc" and m.error >= 40 for m in self.win.measures))

    def test_a_capture_that_cannot_start_is_reported(self):
        def broken():
            raise RuntimeError("écran 3 introuvable")
        report = self.measure(sampler_factory=broken)
        self.assertEqual(report[0].level, "bad")
        self.assertIn("écran 3 introuvable", report[0].text)

    def test_a_capture_that_fails_midway_is_reported(self):
        screen = FakeScreen(self.win)

        def factory():
            sampler = screen.factory()
            original = sampler._grab
            sampler._grab = lambda region: original(region) if screen.calls < 4 else (_ for _ in ()).throw(OSError("perdu"))
            return sampler
        report = self.measure(sampler_factory=factory)
        self.assertIn("perdu", report[0].text)

    def test_the_demo_controller_is_not_pretended_tested(self):
        self.sv.controller.status.device = "mode démo (aucun matériel)"
        report = self.measure()
        self.assertIn("Mode démo", " ".join(line.text for line in report))

    def test_buttons_are_locked_during_the_measure_then_released(self):
        self.go("measure")
        self.win._factory = FakeScreen(self.win).factory
        self.win._start_measure()
        self.assertFalse(self.win.next_btn.isEnabled())
        while self.win._m is not None:
            self.win._measure_tick(1.0)
        self.assertTrue(self.win.next_btn.isEnabled())
        self.assertTrue(self.win.again_btn.isEnabled())

    def test_leaving_the_step_closes_the_screen_reader(self):
        self.go("measure")
        screen = FakeScreen(self.win)
        sampler = screen.factory()
        exits = []
        sampler.__exit__ = lambda *a: exits.append(1)
        self.win._factory = lambda: sampler
        self.win._start_measure()
        self.win._go(self.win.index + 1)
        self.assertEqual(exits, [1])


class Finishing(Wizard):
    def dirty(self):
        self.go("colors2")
        self.slide("saturation", 2.7)
        self.go("colors")
        combo = self.win.controls["order"]
        combo.setCurrentIndex(combo.findData("BGR"))
        self.go("grays")
        self.slide("brightness", 0.4)

    def test_summary_lists_the_changes(self):
        self.dirty()
        self.go("summary")
        text = self.win.report_label.text()
        self.assertIn("Saturation", text)
        self.assertIn("1,60 → 2,70", text)
        self.assertIn("Ordre des couleurs", text)
        self.assertIn("RGB → BGR", text)
        self.assertIn("Luminosité", text)

    def test_summary_without_changes_says_so(self):
        self.go("summary")
        self.assertIn("Aucun réglage", self.win.report_label.text())

    def test_keeping_saves_the_date_and_restores_mode_and_power(self):
        self.win.finish(False)
        self.sv.select_mode("rainbow", power_on=False)
        self.sv.set_power(False)
        win = ui.CalibrationWindow(self.sv, windowed=True)
        win._factory = FakeScreen(win).factory
        win.open()
        self.win = win
        results = []
        win.done.connect(results.append)
        win._go(1)
        win._go(4)
        self.assertEqual(self.sv.controller.mode_id, "ambilight")          # pendant la calibration : Ambilight réel
        self.assertTrue(self.sv.controller.power)
        self.slide("wb_b", 0.7)
        before = time.time()
        win.finish(True)
        self.assertEqual(results, [True])
        self.assertGreaterEqual(self.state.last_calibration, before)
        self.assertEqual(self.state.modes["ambilight"]["wb_b"], 0.7)        # réglage gardé
        self.assertEqual(self.sv.controller.mode_id, "rainbow")             # comme avant
        self.assertEqual(self.state.mode, "rainbow")
        self.assertFalse(self.sv.controller.power)
        self.assertFalse(self.sv.controller.testing)
        self.assertFalse(win.isVisible())

    def test_cancelling_puts_everything_back(self):
        before_params = dict(self.state.modes["ambilight"])
        before_order, before_brightness = self.settings.color_order, self.state.brightness
        self.dirty()
        results = []
        self.win.done.connect(results.append)
        self.win.finish(False)
        self.assertEqual(results, [False])
        self.assertEqual(self.state.modes["ambilight"], before_params)
        self.assertEqual(self.settings.color_order, before_order)
        self.assertAlmostEqual(self.state.brightness, before_brightness)
        self.assertEqual(self.state.last_calibration, 0.0)

    def test_cancelling_restores_the_strip_layout_too(self):
        before = (self.settings.leds_top, self.settings.side_order, self.settings.reverse_strip)
        self.go("count")
        self.win.controls["count_top"].changed.emit(10)
        self.go("layout")
        self.win.controls["direction"].changed.emit(True)
        self.assertNotEqual((self.settings.leds_top, self.settings.side_order, self.settings.reverse_strip), before)
        self.win.finish(False)
        self.assertEqual((self.settings.leds_top, self.settings.side_order, self.settings.reverse_strip), before)

    def test_escape_cancels_and_closing_the_window_cancels(self):
        self.dirty()
        self.win.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertTrue(self.win._finished)
        self.assertEqual(self.settings.color_order, "RGB")
        second = ui.CalibrationWindow(self.sv, windowed=True)
        second._factory = FakeScreen(second).factory
        second.open()
        second._go(4)
        self.slide_on(second, "wb_r", 0.5)
        second.close()
        self.assertEqual(self.state.modes["ambilight"]["wb_r"], 1.0)
        second.deleteLater()

    def slide_on(self, win, key, value):
        win.controls[key].set_value(value)
        win.controls[key].changed.emit(value)

    def test_finishing_twice_is_harmless(self):
        self.win.finish(True)
        self.win.finish(False)
        self.assertGreater(self.state.last_calibration, 0)

    def test_the_final_step_button_keeps_the_settings(self):
        self.go("summary")
        self.win.next_btn.click()
        self.assertTrue(self.win._finished)
        self.assertGreater(self.state.last_calibration, 0)


class InTheApp(base.Base):
    def tearDown(self):
        wizard = getattr(self.window, "_calibration", None)
        if wizard is not None:
            wizard.finish(False)
        super().tearDown()

    def test_hardware_page_offers_the_calibration_and_shows_when_it_was_done(self):
        page = self.window.pages["hardware"]
        self.assertEqual(page.calibrate_btn.text(), "Lancer la calibration")
        self.assertIn("Pas encore calibrée", page.calibrate_row.desc.text())
        self.state.last_calibration = time.mktime((2026, 12, 20, 14, 30, 0, 0, 0, -1))
        self.sv.calibration_changed.emit()
        self.assertIn("20/12/2026 à 14:30", page.calibrate_row.desc.text())

    def test_ambilight_settings_have_a_shortcut_and_other_modes_do_not(self):
        panel = self.window.pages["modes"].panel
        titles = [row.title.text() for _, row in panel.rows]
        self.assertIn("Calibration guidée", titles)
        self.assertEqual(titles[-1], "Calibration guidée")
        from ambilight.modes import MODE_BY_ID
        panel.show_mode(MODE_BY_ID["rainbow"])
        self.assertNotIn("Calibration guidée", [row.title.text() for _, row in panel.rows])
        panel.show_mode(MODE_BY_ID["ambilight"])

    def test_the_buttons_open_one_wizard_at_a_time_and_closing_it_notifies(self):
        with mock.patch.object(ui.CalibrationWindow, "open") as opened:
            self.window.pages["hardware"].calibrate_btn.click()
            first = self.window._calibration
            self.window.open_calibration()
            self.assertIs(self.window._calibration, first)
            opened.assert_called_once()
        notices = []
        self.sv.notice.connect(notices.append)
        changed = []
        self.sv.calibration_changed.connect(lambda: changed.append(1))
        first.finish(True)
        self.assertIsNone(self.window._calibration)
        self.assertEqual(notices[-1], "Calibration enregistrée.")
        self.assertEqual(changed, [1])
        with mock.patch.object(ui.CalibrationWindow, "open"):
            self.window.open_calibration()
        self.window._calibration.finish(False)
        self.assertIn("annulée", notices[-1])


class Screens(unittest.TestCase):
    def test_target_screen_falls_back_to_the_primary_one_without_capture(self):
        from ambilight.config import Settings
        with mock.patch.dict("sys.modules", {"mss": None}):
            self.assertIs(ui.target_screen(Settings()), QApplication.primaryScreen())


if __name__ == "__main__":
    unittest.main()
