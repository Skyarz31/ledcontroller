"""Vidéos protégées (Netflix, Disney+...) : reconnues quand la capture ne voit plus que du noir."""
import unittest

import numpy as np

from ambilight import protected
from ambilight.modes import AmbilightMode, ModeContext
from ambilight.protected import DELAY, ProtectedDetector, lit_share, service_in
from tests.test_immersion import top_only
from tests.test_pipeline import FakeScreen


class Services(unittest.TestCase):
    def test_browser_and_app_titles_are_recognised(self):
        self.assertEqual(service_in("Stranger Things | Netflix - Google Chrome"), "Netflix")
        self.assertEqual(service_in("Netflix"), "Netflix")
        self.assertEqual(service_in("Regarder Encanto | Disney+ et 2 pages de plus - Personnel - Microsoft Edge"),
                         "Disney+")
        self.assertEqual(service_in("Prime Video : The Boys — Mozilla Firefox"), "Prime Video")
        self.assertEqual(service_in("myCANAL - Google Chrome"), "Canal+")

    def test_ordinary_windows_are_not(self):
        for title in ("YouTube - Google Chrome", "LED Controller", "", "Maximum - Bloc-notes", "Explorateur"):
            self.assertIsNone(service_in(title), title)


class LitShare(unittest.TestCase):
    def test_black_with_subtitles_is_still_black(self):
        frame = np.zeros((1080, 1920, 4), np.uint8)
        frame[950:1000, 700:1200, :3] = 255                    # une ligne de sous-titres
        self.assertLess(lit_share(frame), protected.BLACK_SHARE)

    def test_a_dark_scene_is_not_black(self):
        frame = np.full((1080, 1920, 4), 30, np.uint8)
        self.assertGreater(lit_share(frame), 0.5)


class Detector(unittest.TestCase):
    def make(self, title="Netflix - Google Chrome", rect=(0, 0, 1920, 1080), monitor=None):
        self.calls = 0

        def foreground():
            self.calls += 1
            return (title, rect) if title is not None else None
        return ProtectedDetector(foreground, monitor)

    def test_needs_black_for_a_while(self):
        d = self.make()
        self.assertIsNone(d.update(True, 0.0))
        self.assertIsNone(d.update(True, DELAY - 0.1))
        self.assertEqual(d.update(True, DELAY + 0.1), "Netflix")

    def test_picture_back_resets_at_once(self):
        d = self.make()
        d.update(True, 0.0)
        d.update(True, DELAY + 0.1)
        self.assertIsNone(d.update(False, DELAY + 0.2))
        self.assertIsNone(d.update(True, DELAY + 0.3))            # le délai repart de zéro

    def test_black_from_another_window_is_a_real_black(self):
        d = self.make(title="Lecteur multimédia")
        d.update(True, 0.0)
        self.assertIsNone(d.update(True, DELAY + 1))

    def test_the_window_must_be_on_the_captured_screen(self):
        d = self.make(rect=(-1920, 0, 0, 1080), monitor=(0, 0, 2560, 1440))
        d.update(True, 0.0)
        self.assertIsNone(d.update(True, DELAY + 1))
        d = self.make(rect=(100, 100, 2400, 1300), monitor=(0, 0, 2560, 1440))
        d.update(True, 0.0)
        self.assertEqual(d.update(True, DELAY + 1), "Netflix")

    def test_the_foreground_window_is_not_read_every_frame(self):
        d = self.make()
        d.update(True, 0.0)
        for i in range(30):
            d.update(True, DELAY + i / 60)                       # 30 images en une demi-seconde
        self.assertLessEqual(self.calls, 2)

    def test_a_failing_windows_call_is_harmless(self):
        def broken():
            raise OSError("accès refusé")
        d = ProtectedDetector(broken)
        d.update(True, 0.0)
        self.assertIsNone(d.update(True, DELAY + 1))


class InTheMode(unittest.TestCase):
    def make(self, rgb, title="Netflix - Google Chrome", **params):
        s = top_only(band_depth=0.25)
        self.screen = FakeScreen(rgb)
        values = AmbilightMode.defaults()
        values.update({"smoothing": 0.0, "steady": 0.0, **params})
        ctx = ModeContext(s, values, self.screen.grab, self.screen.size,
                          foreground=lambda: (title, (0, 0, 160, 90)))
        mode = AmbilightMode(ctx)
        mode.open()
        self.addCleanup(mode.close)
        return mode

    def run_for(self, mode, seconds):
        out = None
        for _ in range(int(seconds * 30) + 1):
            out = mode.render(1 / 30)
        return out

    def test_netflix_black_turns_into_a_warm_glow_with_an_explanation(self):
        mode = self.make(np.zeros((90, 160, 3), np.uint8))
        self.assertEqual(self.run_for(mode, 0.5).max(), 0)        # d'abord : un noir comme un autre
        out = self.run_for(mode, DELAY + 0.5)
        self.assertGreater(out[:, 0].min(), 60)                   # lueur chaude : rouge > vert > bleu
        self.assertTrue((out[:, 0] > out[:, 1]).all() and (out[:, 1] > out[:, 2]).all())
        self.assertIn("Netflix", mode.status)
        self.assertIn("Netflix", mode.alert)

    def test_the_off_choice_keeps_them_off_but_still_explains(self):
        mode = self.make(np.zeros((90, 160, 3), np.uint8), protected="off")
        out = self.run_for(mode, DELAY + 0.5)
        self.assertEqual(out.max(), 0)
        self.assertIn("Netflix", mode.status)

    def test_a_black_screen_elsewhere_stays_black(self):
        mode = self.make(np.zeros((90, 160, 3), np.uint8), title="YouTube - Google Chrome")
        self.assertEqual(self.run_for(mode, DELAY + 1).max(), 0)
        self.assertEqual(mode.alert, "")

    def test_when_the_picture_comes_back_the_leds_follow_it(self):
        mode = self.make(np.zeros((90, 160, 3), np.uint8))
        self.run_for(mode, DELAY + 0.5)
        self.screen.bgra[..., 0] = 200                           # bleu (les pixels sont en BGRA)
        out = mode.render(1 / 30)
        self.assertGreater(out[:, 2].min(), out[:, 0].max())     # bleu, plus de lueur
        self.assertEqual(mode.alert, "")


if __name__ == "__main__":
    unittest.main()
