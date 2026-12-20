"""Calibration : étapes cohérentes, côtés de la bande, mesure de la capture, bilan, test « segment » du contrôleur."""
import unittest

import numpy as np

from ambilight import calibration as cal
from ambilight.appstate import AppState
from ambilight.config import SIDES, Settings
from ambilight.controller import TestPattern
from ambilight.modes.ambilight_mode import AmbilightMode


class Steps(unittest.TestCase):
    def test_ids_are_unique_and_the_ends_are_the_measure_and_the_summary(self):
        ids = [s.id for s in cal.STEPS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids[-2:], ["measure", "summary"])
        self.assertEqual(set(ids), set(cal.STEP_BY_ID))

    def test_every_step_is_explained_and_titled(self):
        for step in cal.STEPS:
            self.assertGreater(len(step.title), 3, step.id)
            self.assertGreater(len(step.text), 40, step.id)
            self.assertIn(step.how, ("capture", "test", "measure", "summary"))

    def test_controls_point_at_real_ambilight_settings(self):
        keys = {p.key for p in AmbilightMode.params}
        kinds = {"param", "order", "corner", "direction", "counts", "brightness"}
        for step in cal.STEPS:
            for control in step.controls:
                self.assertIn(control.kind, kinds, step.id)
                if control.kind == "param":
                    self.assertIn(control.key, keys, step.id)

    def test_swatches_are_valid_colours_and_steps_that_cycle_have_a_period(self):
        for step in cal.STEPS:
            for name, rgb in step.swatches:
                self.assertTrue(name)
                self.assertEqual(len(rgb), 3)
                self.assertTrue(all(0 <= c <= 255 for c in rgb), (step.id, name))
            if len(step.swatches) > 1:
                self.assertGreater(step.period, 0.5)
        for name, rgb in cal.MEASURE_SWATCHES:
            self.assertTrue(all(0 <= c <= 255 for c in rgb))

    def test_what_is_calibrated_covers_everything(self):
        controlled = {c.key or c.kind for s in cal.STEPS for c in s.controls}
        for wanted in ("order", "corner", "direction", "counts", "black_below", "wb_r", "wb_g", "wb_b", "saturation",
                       "vivid", "gamma", "brightness", "smoothing", "reactivity", "dark"):
            self.assertIn(wanted, controlled)

    def test_the_black_step_goes_from_black_to_dark_greys_and_the_speed_step_jumps(self):
        black = cal.STEP_BY_ID["black"]
        levels = [rgb[0] for _, rgb in black.swatches]
        self.assertEqual(levels[0], 0)
        self.assertEqual(levels, sorted(levels))
        self.assertEqual(cal.STEP_BY_ID["speed"].fade, 0.0)           # les changements brusques ne sont pas adoucis


class Sides(unittest.TestCase):
    def test_ranges_cover_the_whole_strip_without_overlap(self):
        s = Settings()
        ranges = cal.side_ranges(s)
        self.assertEqual(set(ranges), {"top", "right", "left"})        # pas de LED en bas
        self.assertEqual({side: count for side, (_, count) in ranges.items()}, {"top": 29, "right": 17, "left": 17})
        covered = sorted(n for first, count in ranges.values() for n in range(first, first + count))
        self.assertEqual(covered, list(range(1, 64)))

    def test_the_first_led_is_where_the_layout_says(self):
        s = Settings()                                                   # démarre en bas à droite, sens antihoraire
        ranges = cal.side_ranges(s)
        self.assertEqual(ranges["right"][0], 1)                          # le côté droit est parcouru en premier
        self.assertEqual(ranges["top"][0], 18)
        self.assertEqual(ranges["left"][0], 47)

    def test_ranges_follow_a_clockwise_strip(self):
        s = Settings(side_order=("top", "right", "bottom", "left"), reverse_strip=False, leds_bottom=0)
        self.assertEqual(cal.side_ranges(s)["top"], (1, 29))
        self.assertEqual(cal.side_ranges(s)["right"], (30, 17))

    def test_lit_sides_keep_the_screen_order_and_skip_empty_ones(self):
        self.assertEqual(cal.lit_sides(Settings()), ["top", "right", "left"])
        self.assertEqual(cal.lit_sides(Settings(leds_bottom=5)), list(SIDES))


class RangeTest(unittest.TestCase):
    def test_a_range_lights_only_its_leds(self):
        frame = TestPattern("range", 63, color=(0, 90, 255), index=18, count=29).render(0.1)
        lit = np.flatnonzero(frame.any(axis=1)) + 1
        self.assertEqual(list(lit), list(range(18, 47)))
        self.assertEqual(tuple(frame[17]), (0, 90, 255))
        self.assertFalse(frame[0].any())

    def test_a_range_never_runs_past_the_strip(self):
        frame = TestPattern("range", 10, index=8, count=20).render(0.1)
        self.assertEqual(int(frame.any(axis=1).sum()), 3)
        self.assertEqual(TestPattern("range", 10, index=99, count=2).render(0.1).any(axis=1).sum(), 1)


class Measuring(unittest.TestCase):
    def test_the_typical_colour_ignores_a_few_odd_leds(self):
        strip = np.full((63, 3), (250, 250, 250), dtype=np.uint8)
        strip[:5] = (0, 0, 0)
        self.assertEqual(cal.strip_color(strip), (250, 250, 250))

    def test_error_is_the_worst_channel(self):
        m = cal.measure("Rouge", (255, 0, 0), np.full((10, 3), (240, 30, 4), dtype=np.uint8))
        self.assertEqual(m.error, 30)
        self.assertEqual(m.got, (240, 30, 4))

    def good(self):
        return [cal.measure(n, rgb, np.tile(rgb, (20, 1))) for n, rgb in cal.MEASURE_SWATCHES]

    def report(self, measures=None, **kw):
        args = dict(capture_ms=20.0, target_fps=40, send_fps=39.0, connected=True, demo=False, lamps=63, configured=63,
                    firmware="1.9.4", problem="")
        args.update(kw)
        return cal.build_report(self.good() if measures is None else measures, **args)

    def levels(self, lines):
        return [line.level for line in lines]

    def test_a_perfect_system_is_all_green(self):
        lines = self.report()
        self.assertEqual(set(self.levels(lines)), {"ok"})
        text = " ".join(line.text for line in lines)
        self.assertIn("fidèlement", text)
        self.assertIn("1.9.4", text)
        self.assertIn("63", text)

    def test_a_tinted_capture_is_flagged_with_advice(self):
        bad = [cal.measure("Blanc", (255, 255, 255), np.tile((255, 255, 235), (20, 1)))]
        lines = self.report(bad)
        self.assertEqual(lines[0].level, "warn")
        self.assertIn("HDR", lines[0].text)
        self.assertIn("(255, 255, 235)", lines[0].text)
        worse = [cal.measure("Blanc", (255, 255, 255), np.tile((255, 255, 120), (20, 1)))]
        self.assertEqual(self.report(worse)[0].level, "bad")

    def test_a_failed_capture_is_reported_not_hidden(self):
        lines = self.report([], problem="écran 3 introuvable")
        self.assertEqual(lines[0].level, "bad")
        self.assertIn("écran 3 introuvable", lines[0].text)
        self.assertFalse(any("Capture :" in line.text for line in lines))

    def test_slow_capture_suggests_what_to_do(self):
        lines = self.report(capture_ms=60.0)
        slow = next(line for line in lines if line.text.startswith("Capture :"))
        self.assertEqual(slow.level, "warn")
        self.assertIn("images par seconde", slow.text)

    def test_demo_mode_does_not_pretend_to_test_the_controller(self):
        lines = self.report(demo=True, connected=False)
        self.assertIn("Mode démo", " ".join(l.text for l in lines))
        self.assertNotIn("bad", self.levels(lines))

    def test_a_missing_controller_is_an_error(self):
        lines = self.report(connected=False)
        self.assertIn("bad", self.levels(lines))

    def test_a_wrong_led_count_is_flagged(self):
        lines = self.report(lamps=60, configured=63)
        flagged = next(l for l in lines if "annonce 60" in l.text)
        self.assertEqual(flagged.level, "warn")

    def test_slow_sending_is_flagged(self):
        lines = self.report(send_fps=10.0)
        self.assertEqual(next(l for l in lines if l.text.startswith("Envoi")).level, "warn")


class Snapshot(unittest.TestCase):
    def test_changes_list_only_what_moved(self):
        settings, state = Settings(), AppState()
        before = cal.take_snapshot(settings, state)
        self.assertEqual(cal.changes(before, settings, state, {"saturation": "Saturation"}), [])
        state.set_param("ambilight", "saturation", 2.2)
        state.set_param("ambilight", "wb_b", 0.8)                    # pas dans les libellés fournis : ignoré
        settings.color_order = "GRB"
        state.brightness = 0.5
        out = cal.changes(before, settings, state, {"saturation": "Saturation"})
        self.assertEqual(out, [("Ordre des couleurs", "RGB", "GRB"), ("Saturation", "1,60", "2,20"),
                               ("Luminosité", "1,00", "0,50")])

    def test_snapshot_is_a_copy(self):
        settings, state = Settings(), AppState()
        before = cal.take_snapshot(settings, state)
        state.set_param("ambilight", "saturation", 3.0)
        self.assertEqual(before["params"]["saturation"], 1.6)

    def test_value_formatting(self):
        self.assertEqual(cal.fmt_value(True), "oui")
        self.assertEqual(cal.fmt_value(1.6), "1,60")
        self.assertEqual(cal.fmt_value(("bottom", "left")), "bottom › left")


class StateField(unittest.TestCase):
    def test_last_calibration_is_sanitized(self):
        self.assertEqual(AppState(last_calibration="oops").last_calibration, 0.0)
        self.assertEqual(AppState(last_calibration=-5).last_calibration, 0.0)
        self.assertEqual(AppState(last_calibration=1234.5).last_calibration, 1234.5)


if __name__ == "__main__":
    unittest.main()
