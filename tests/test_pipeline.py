import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

from ambilight import capture, layout
from ambilight.colors import Smoother, correct, reorder_channels
from ambilight.config import Settings


def settings(**kw) -> Settings:
    base = dict(leds_top=4, leds_right=2, leds_bottom=4, leds_left=2,
                side_order=("top", "right", "bottom", "left"), reverse_strip=False,
                saturation=1.0, gamma=1.0, white_balance=(1.0, 1.0, 1.0), brightness=1.0,
                smoothing=0.0, pixel_step=1)
    base.update(kw)
    return Settings(**base).validate()


class FakeScreen:
    """Écran RGB injecté dans le sampler (les pixels sont stockés en BGRA, comme mss)."""

    def __init__(self, rgb: np.ndarray):
        h, w, _ = rgb.shape
        self.size = (w, h)
        self.bgra = np.zeros((h, w, 4), np.uint8)
        self.bgra[..., 0], self.bgra[..., 1], self.bgra[..., 2] = rgb[..., 2], rgb[..., 1], rgb[..., 0]
        self.bgra[..., 3] = 255

    def grab(self, region):
        x, y, w, h = region
        return self.bgra[y:y + h, x:x + w]


def sample(s: Settings, rgb: np.ndarray) -> np.ndarray:
    screen = FakeScreen(rgb)
    with capture.ScreenSampler(s, screen.grab, screen.size) as sampler:
        return sampler.sample()


def blank(w=200, h=100, fill=(0, 0, 0)):
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = fill
    return img


class Capture(unittest.TestCase):
    def test_bgra_is_converted_to_rgb(self):
        pixel = np.array([[[10, 20, 30, 255]]], np.uint8)  # B, G, R, A
        self.assertEqual(capture.bgra_to_rgb(pixel, 1).tolist(), [[[30, 20, 10]]])

    def test_mean_does_not_overflow_in_uint8(self):
        # 10 000 pixels à 255 : une somme en uint8 déborderait
        out = sample(settings(), blank(fill=(255, 255, 255)))
        np.testing.assert_allclose(out, 255.0, atol=1e-3)

    def test_zone_edges_cover_everything_even_when_short(self):
        starts, ends = capture.zone_edges(2, 5)
        self.assertTrue((ends > starts).all())
        self.assertTrue((ends <= 2).all())

    def only(self, **sides):
        counts = dict(leds_top=0, leds_right=0, leds_bottom=0, leds_left=0)
        counts.update(sides)
        return settings(**counts)

    def test_top_reads_left_to_right(self):
        img = blank()
        img[:12, :100] = (255, 0, 0)
        img[:12, 100:] = (0, 0, 255)
        out = sample(self.only(leds_top=2), img)
        np.testing.assert_allclose(out, [(255, 0, 0), (0, 0, 255)], atol=1)

    def test_right_reads_top_to_bottom(self):
        img = blank()
        img[:50, 176:] = (255, 0, 0)
        img[50:, 176:] = (0, 0, 255)
        out = sample(self.only(leds_right=2), img)
        np.testing.assert_allclose(out, [(255, 0, 0), (0, 0, 255)], atol=1)

    def test_bottom_reads_right_to_left(self):
        img = blank()
        img[88:, :100] = (255, 0, 0)   # gauche
        img[88:, 100:] = (0, 0, 255)   # droite
        out = sample(self.only(leds_bottom=2), img)
        np.testing.assert_allclose(out, [(0, 0, 255), (255, 0, 0)], atol=1)

    def test_left_side_reads_bottom_to_top(self):
        s = settings(leds_top=0, leds_right=0, leds_bottom=0, leds_left=2)
        img = blank()
        img[:50, :24] = (255, 0, 0)     # gauche haut
        img[50:, :24] = (0, 0, 255)     # gauche bas
        out = sample(s, img)
        np.testing.assert_allclose(out[0], (0, 0, 255), atol=1)   # LED 1 = bas
        np.testing.assert_allclose(out[1], (255, 0, 0), atol=1)   # LED 2 = haut

    def test_only_edge_bands_are_analysed(self):
        s = settings(band_depth=0.12)
        img = blank()
        img[20:80, 30:170] = (255, 255, 255)   # centre : hors des bandes
        np.testing.assert_allclose(sample(s, img), 0.0, atol=1e-3)


class Layout(unittest.TestCase):
    def test_side_order_and_reverse(self):
        s = settings(leds_top=2, leds_right=1, leds_bottom=2, leds_left=1)
        base = [("top", 0), ("top", 1), ("right", 0), ("bottom", 0), ("bottom", 1), ("left", 0)]
        self.assertEqual(layout.led_map(s), base)
        self.assertEqual(layout.led_map(replace(s, reverse_strip=True)), base[::-1])
        rotated = replace(s, side_order=("left", "top", "right", "bottom"))
        self.assertEqual(layout.led_map(rotated)[0], ("left", 0))

    def test_assemble_matches_led_map(self):
        s = settings(leds_top=2, leds_right=1, leds_bottom=2, leds_left=1, reverse_strip=True)
        sides = {side: np.full((s.leds_on(side), 3), i, np.float32) for i, side in enumerate(layout.SIDES)}
        strip = layout.assemble(sides, s)
        expected = [layout.SIDES.index(side) for side, _ in layout.led_map(s)]
        self.assertEqual(strip[:, 0].tolist(), expected)

    def test_positions_follow_the_strip(self):
        s = settings(leds_top=2, leds_right=0, leds_bottom=0, leds_left=0)
        self.assertEqual(layout.led_positions(s), [(0.25, 0.0), (0.75, 0.0)])


class Colors(unittest.TestCase):
    def test_neutral_settings_keep_colors_untouched(self):
        rgb = np.array([[50, 0, 0], [10, 200, 90]], np.float32)
        np.testing.assert_array_equal(correct(rgb, settings()), [[50, 0, 0], [10, 200, 90]])

    def test_no_max_channel_normalisation(self):
        # DX Light ferait passer (50, 0, 0) à (255, 0, 0)
        out = correct(np.array([[50, 0, 0]], np.float32), settings())
        self.assertEqual(out[0].tolist(), [50, 0, 0])

    def test_saturation_zero_gives_gray_and_boost_widens_gap(self):
        rgb = np.array([[200, 100, 100]], np.float32)
        gray = correct(rgb, settings(saturation=0.0))[0]
        self.assertTrue(gray.max() - gray.min() <= 1)
        boosted = correct(rgb, settings(saturation=1.5))[0]
        self.assertGreater(int(boosted[0]) - int(boosted[1]), 100)

    def test_gamma_darkens_midtones_and_keeps_extremes(self):
        out = correct(np.array([[0, 128, 255]], np.float32), settings(gamma=2.2))[0]
        self.assertEqual((out[0], out[2]), (0, 255))
        self.assertAlmostEqual(int(out[1]), round(255 * (128 / 255) ** 2.2), delta=1)

    def test_white_balance_pulls_blue_down_on_white(self):
        out = correct(np.array([[255, 255, 255]], np.float32),
                      settings(white_balance=(1.0, 0.92, 0.70)))[0]
        self.assertEqual(out[:2].tolist(), [255, 235])
        self.assertAlmostEqual(int(out[2]), 178.5, delta=1)

    def test_brightness_scales(self):
        out = correct(np.array([[200, 100, 50]], np.float32), settings(brightness=0.5))[0]
        self.assertEqual(out.tolist(), [100, 50, 25])

    def test_color_order(self):
        rgb = np.array([[1, 2, 3]], np.uint8)
        self.assertEqual(reorder_channels(rgb, "RGB").tolist(), [[1, 2, 3]])
        self.assertEqual(reorder_channels(rgb, "GRB").tolist(), [[2, 1, 3]])
        self.assertEqual(reorder_channels(rgb, "BGR").tolist(), [[3, 2, 1]])

    def test_ema_smoothing(self):
        sm = Smoother()
        sm.update(np.zeros((1, 3), np.float32), 0.5)
        out = sm.update(np.full((1, 3), 100, np.float32), 0.5)
        np.testing.assert_allclose(out, 50.0)
        out = sm.update(np.full((1, 3), 100, np.float32), 0.5)
        np.testing.assert_allclose(out, 75.0)


class ConfigFile(unittest.TestCase):
    def test_json_round_trip(self):
        s = settings(saturation=1.8, white_balance=(1.0, 0.8, 0.6), side_order=("left", "top", "right", "bottom"))
        with tempfile.TemporaryDirectory() as d:
            path = s.save(Path(d) / "config.json")
            self.assertEqual(Settings.load(path), s)

    def test_missing_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(Settings.load(Path(d) / "absent.json"), Settings().validate())

    def test_unknown_key_and_bad_values_are_rejected(self):
        with self.assertRaises(ValueError):
            Settings.from_dict({"saturaton": 1.0})
        with self.assertRaises(ValueError):
            Settings.from_dict({"color_order": "RGG"})
        with self.assertRaises(ValueError):
            Settings.from_dict({"side_order": ["top", "top", "left", "right"]})

    def test_defaults_match_the_requested_values(self):
        d = Settings()
        self.assertEqual((d.band_depth, d.pixel_step), (0.12, 4))
        # couleurs vives comme DX Light : saturation poussée, ni gamma ni balance des blancs qui ternissent
        self.assertEqual((d.saturation, d.gamma, d.white_balance), (1.6, 1.0, (1.0, 1.0, 1.0)))
        self.assertEqual(d.packet_delay, 0.004)
        # la bande par défaut est celle du PC SYNC Backlight 27" (63 LED, haut + gauche + droite)
        self.assertEqual((d.leds_top, d.leds_right, d.leds_bottom, d.leds_left, d.total_leds), (29, 17, 0, 17, 63))


class AmbilightModeEndToEnd(unittest.TestCase):
    def test_mode_renders_corrected_colors_from_the_fake_screen(self):
        from ambilight.modes import AmbilightMode, ModeContext

        s = settings(leds_top=1, leds_right=0, leds_bottom=0, leds_left=0)
        screen = FakeScreen(blank(fill=(255, 0, 0)))
        params = AmbilightMode.defaults()
        params.update(smoothing=0.0, saturation=1.0, gamma=1.0, wb_r=1.0, wb_g=1.0, wb_b=0.5)
        mode = AmbilightMode(ModeContext(s, params, screen.grab, screen.size))
        mode.open()
        try:
            out = mode.render(0.03)
        finally:
            mode.close()
        self.assertEqual(out.tolist(), [[255, 0, 0]])


if __name__ == "__main__":
    unittest.main()
