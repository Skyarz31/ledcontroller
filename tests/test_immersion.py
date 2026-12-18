"""Précision de l'ambilight : lumière réelle, poids du bord, couleurs franches, bandes noires, lissage adaptatif."""
import unittest

import numpy as np

from ambilight import capture
from ambilight.capture import BarDetector, SampleOptions, zone_colors
from ambilight.colors import Smoother
from ambilight.config import Settings
from ambilight.modes import AmbilightMode, ModeContext
from tests.test_pipeline import FakeScreen, blank, settings


def top_only(**extra):
    base = dict(leds_top=4, leds_right=0, leds_bottom=0, leds_left=0, band_depth=0.5, pixel_step=1)
    base.update(extra)
    return Settings(**base).validate()


def sampler(s, rgb, **options):
    screen = FakeScreen(rgb)
    sm = capture.ScreenSampler(s, screen.grab, screen.size)
    sm.options = SampleOptions(**options)
    return sm.__enter__()


class LinearLight(unittest.TestCase):
    def test_half_black_half_white_is_brighter_than_the_naive_mean(self):
        rgb = np.zeros((20, 8, 3), np.uint8)
        rgb[::2] = 255                                           # lignes alternées noir / blanc
        naive = zone_colors(rgb, 1, True, SampleOptions())[0, 0]
        real = zone_colors(rgb, 1, True, SampleOptions(linear=True), edge_first=True)[0, 0]
        self.assertAlmostEqual(float(naive), 127.5, places=1)
        self.assertGreater(real, 180)                            # moitié de la lumière ≈ 188 en sRGB

    def test_uniform_colors_are_unchanged_by_every_option(self):
        rgb = np.full((10, 12, 3), (200, 60, 30), np.uint8)
        got = zone_colors(rgb, 3, True, SampleOptions(linear=True, vivid=1, edge_focus=1), edge_first=True)
        np.testing.assert_allclose(got, np.tile([200, 60, 30], (3, 1)), atol=1.0)

    def test_round_trip_of_the_transfer_curve(self):
        values = np.arange(256, dtype=np.float32)
        back = capture.linear_to_srgb(capture._TO_LINEAR[values.astype(np.uint8)])
        np.testing.assert_allclose(back, values, atol=0.6)


class EdgeFocus(unittest.TestCase):
    def band(self):
        rgb = np.zeros((10, 4, 3), np.uint8)
        rgb[0] = (255, 0, 0)                                     # la frange qui touche le bord : rouge
        rgb[1:] = (0, 0, 255)                                    # le fond de la bande : bleu
        return rgb

    def test_the_edge_wins_when_focus_is_high(self):
        flat = zone_colors(self.band(), 1, True, SampleOptions(edge_focus=0.001), edge_first=True)[0]
        focused = zone_colors(self.band(), 1, True, SampleOptions(edge_focus=1.0), edge_first=True)[0]
        self.assertGreater(focused[0], flat[0])
        self.assertLess(focused[2], flat[2])

    def test_edge_direction_follows_the_side(self):
        rgb = self.band()[::-1]                                  # bord en bas (côté bas de l'écran)
        got = zone_colors(rgb, 1, True, SampleOptions(edge_focus=1.0), edge_first=False)[0]
        self.assertGreater(got[0], got[2] * 0.3)                 # le rouge, à la dernière ligne, pèse davantage
        wrong = zone_colors(rgb, 1, True, SampleOptions(edge_focus=1.0), edge_first=True)[0]
        self.assertGreater(got[0], wrong[0])

    def test_vertical_sides_use_columns(self):
        rgb = np.zeros((4, 10, 3), np.uint8)
        rgb[:, 0] = (0, 255, 0)
        rgb[:, 1:] = (0, 0, 0)
        got = zone_colors(rgb, 2, False, SampleOptions(edge_focus=1.0), edge_first=True)
        flat = zone_colors(rgb, 2, False, SampleOptions(edge_focus=0.001), edge_first=True)
        self.assertGreater(got[0, 1], flat[0, 1])


class VividWeighting(unittest.TestCase):
    def test_a_strong_color_beats_a_dull_background(self):
        rgb = np.full((8, 8, 3), 90, np.uint8)                   # fond gris
        rgb[:, :2] = (230, 20, 20)                               # un peu de rouge franc
        plain = zone_colors(rgb, 1, True, SampleOptions(linear=True))[0]
        vivid = zone_colors(rgb, 1, True, SampleOptions(linear=True, vivid=1.0), edge_first=True)[0]
        self.assertGreater(vivid[0] - vivid[1], plain[0] - plain[1])


class Bars(unittest.TestCase):
    def letterbox(self, bar=20, w=320, h=180):
        img = blank(w, h)
        img[bar:h - bar] = (40, 120, 200)
        return img

    def test_bars_are_measured_on_a_thumbnail(self):
        thumb = self.letterbox().max(axis=2)[::8, ::8]
        top, bottom, left, right = BarDetector.measure(thumb)
        self.assertEqual((left, right), (0, 0))
        self.assertAlmostEqual(top * 8, 20, delta=8)
        self.assertAlmostEqual(bottom * 8, 20, delta=8)

    def test_a_dark_scene_or_a_black_screen_is_never_taken_for_bars(self):
        self.assertEqual(BarDetector.measure(np.zeros((22, 40), np.uint8)), (0, 0, 0, 0))

    def test_subtitles_inside_the_bar_do_not_cancel_it(self):
        img = self.letterbox()
        img[165:170, 120:200] = 255                              # une ligne de sous-titre dans la bande du bas
        top, bottom, *_ = BarDetector.measure(img.max(axis=2)[::8, ::8])
        self.assertGreater(bottom, 0)

    def test_a_bar_needs_time_to_be_adopted_and_goes_away_quickly(self):
        det = BarDetector()
        bgra = np.zeros((180, 320, 4), np.uint8)
        bgra[20:160, :, :3] = (200, 120, 40)
        for _ in range(BarDetector.CONFIRM - 1):
            det.update(bgra)
        self.assertEqual(det.bars, (0, 0, 0, 0))                 # pas encore : une scène sombre ne doit pas suffire
        det.update(bgra)
        self.assertGreater(det.bars[0], 0)
        full = np.full((180, 320, 4), 150, np.uint8)             # l'image reprend tout l'écran
        for _ in range(BarDetector.RELEASE):
            det.update(full)
        self.assertEqual(det.bars, (0, 0, 0, 0))

    def test_leds_follow_the_picture_instead_of_the_black_bars(self):
        s = top_only(band_depth=0.2)
        img = self.letterbox(bar=40, w=320, h=180)               # image bleue entre deux bandes de 40 px
        plain = sampler(s, img, black_bars=False)
        smart = sampler(s, img, black_bars=True)
        for _ in range(BarDetector.CONFIRM + 1):
            got = smart.sample()
            before = plain.sample()
        self.assertLess(before[:, 2].max(), 30)                  # sans détection : le haut voit surtout du noir
        self.assertGreater(got[:, 2].min(), 150)                 # avec : la couleur de l'image
        self.assertGreater(smart.bars_percent[0], 20)

    def test_detection_off_costs_nothing_and_resets(self):
        s = top_only()
        sm = sampler(s, self.letterbox(), black_bars=False)
        sm.sample()
        self.assertEqual(sm.bars_percent, (0, 0))


class AdaptiveSmoothing(unittest.TestCase):
    def test_a_big_change_is_followed_at_once_but_noise_stays_smoothed(self):
        plain, adaptive = Smoother(), Smoother()
        for sm in (plain, adaptive):
            sm.update(np.zeros((1, 3)), 0.8, 1 / 30)
        cut = np.full((1, 3), 255.0)
        a = plain.update(cut, 0.8, 1 / 30)[0, 0]
        b = adaptive.update(cut, 0.8, 1 / 30, reactivity=1.0)[0, 0]
        self.assertGreater(b, a * 2.5)                           # le changement de plan passe presque d'un coup
        noise_plain, noise_adaptive = Smoother(), Smoother()
        for sm in (noise_plain, noise_adaptive):
            sm.update(np.full((1, 3), 100.0), 0.8, 1 / 30)
        n1 = noise_plain.update(np.full((1, 3), 106.0), 0.8, 1 / 30)[0, 0]
        n2 = noise_adaptive.update(np.full((1, 3), 106.0), 0.8, 1 / 30, reactivity=1.0)[0, 0]
        self.assertLess(abs(n2 - n1), 2.0)                       # une petite variation reste lissée presque pareil

    def test_reactivity_zero_is_the_old_behaviour(self):
        a, b = Smoother(), Smoother()
        for sm in (a, b):
            sm.update(np.zeros((2, 3)), 0.5, 1 / 30)
        x = np.array([[200.0, 10, 0], [5, 5, 5]])
        np.testing.assert_allclose(a.update(x, 0.5, 1 / 30), b.update(x, 0.5, 1 / 30, reactivity=0.0))


class WholeMode(unittest.TestCase):
    def make(self, rgb, **params):
        s = top_only(band_depth=0.25)
        screen = FakeScreen(rgb)
        values = AmbilightMode.defaults()
        values.update(smoothing=0.0, saturation=1.0, steady=0.0, black_below=0.0, **params)
        mode = AmbilightMode(ModeContext(s, values, screen.grab, screen.size))
        mode.open()
        self.addCleanup(mode.close)
        return mode

    def test_new_defaults_are_on(self):
        d = AmbilightMode.defaults()
        self.assertTrue(d["bars"] and d["linear"])
        self.assertGreater(d["edge"], 0)
        self.assertGreater(d["vivid"], 0)
        self.assertGreater(d["reactivity"], 0)

    def test_mode_reports_the_bars_it_ignores(self):
        mode = self.make(Bars.letterbox(self, bar=40, w=320, h=180))
        for _ in range(BarDetector.CONFIRM + 2):
            out = mode.render(1 / 30)
        self.assertIn("Bandes noires", mode.status)
        self.assertGreater(out[:, 2].min(), 100)

    def test_old_saved_settings_without_the_new_keys_load_with_defaults(self):
        saved = {"smoothing": 0.3, "saturation": 1.2}
        clean = AmbilightMode.sanitize(saved)
        self.assertEqual(clean["smoothing"], 0.3)
        self.assertEqual(clean["bars"], True)


if __name__ == "__main__":
    unittest.main()
