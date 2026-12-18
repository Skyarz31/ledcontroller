import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ambilight import layout
from ambilight.appstate import AppState
from ambilight.audio import WINDOW, band_edges, spectrum_bands
from ambilight.config import Settings
from ambilight.modes import MODE_BY_ID, MODES, ModeContext, Param
from ambilight.modes.util import hex_to_rgb, hsv_to_rgb


def small_settings(**kw):
    base = dict(leds_top=6, leds_right=3, leds_bottom=6, leds_left=3)
    base.update(kw)
    return Settings(**base).validate()


class Registry(unittest.TestCase):
    def test_ids_are_unique_and_described(self):
        ids = [m.id for m in MODES]
        self.assertEqual(len(ids), len(set(ids)))
        for m in MODES:
            self.assertTrue(m.title and m.summary and m.icon, m.id)
            keys = [p.key for p in m.params]
            self.assertEqual(len(keys), len(set(keys)), m.id)

    def test_defaults_are_valid_for_their_own_param(self):
        for m in MODES:
            for p in m.params:
                self.assertEqual(p.coerce(p.default), p.default, f"{m.id}.{p.key}")

    def test_choice_presets_only_touch_known_params(self):
        for m in MODES:
            keys = {p.key for p in m.params}
            for p in m.params:
                for values in p.applies.values():
                    self.assertTrue(set(values) <= keys, f"{m.id}.{p.key}")


class ParamCoercion(unittest.TestCase):
    def test_slider_is_clamped_and_garbage_falls_back(self):
        p = Param("x", "X", "slider", 0.5, min=0.0, max=1.0)
        self.assertEqual(p.coerce(5), 1.0)
        self.assertEqual(p.coerce(-1), 0.0)
        self.assertEqual(p.coerce("abc"), 0.5)

    def test_color_choice_toggle(self):
        self.assertEqual(Param("c", "C", "color", "#112233").coerce("#ABCDEF"), "#abcdef")
        self.assertEqual(Param("c", "C", "color", "#112233").coerce("rouge"), "#112233")
        choice = Param("k", "K", "choice", "a", options=(("a", "A"), ("b", "B")))
        self.assertEqual(choice.coerce("b"), "b")
        self.assertEqual(choice.coerce("z"), "a")
        self.assertIs(Param("t", "T", "toggle", True).coerce("oui"), True)


class Rendering(unittest.TestCase):
    def render(self, mode_id, frames=5, dt=1 / 30, **params):
        s = small_settings()
        cls = MODE_BY_ID[mode_id]
        p = cls.defaults()
        p.update(params)
        mode = cls(ModeContext(s, p))
        mode.open()
        try:
            out = None
            for _ in range(frames):
                out = np.asarray(mode.render(dt))
        finally:
            mode.close()
        return out, s.total_leds

    def test_effects_return_valid_frames(self):
        for mode_id in ("solid", "rainbow", "breathing", "gradient", "comet", "fire"):
            out, n = self.render(mode_id, frames=40)
            self.assertEqual(out.shape, (n, 3), mode_id)
            self.assertTrue(np.isfinite(out).all(), mode_id)
            self.assertGreaterEqual(out.min(), -1e-3, mode_id)
            self.assertLessEqual(out.max(), 255.001, mode_id)

    def test_solid_is_the_chosen_color(self):
        out, n = self.render("solid", color="#ff8000")
        np.testing.assert_allclose(out, np.tile([255, 128, 0], (n, 1)))

    def test_rainbow_moves_and_covers_the_hue_circle(self):
        a, _ = self.render("rainbow", frames=1, speed=0.5)
        b, _ = self.render("rainbow", frames=20, speed=0.5)
        self.assertFalse(np.allclose(a, b))
        self.assertGreater(len({tuple(np.round(c)) for c in a}), 6)

    def test_breathing_goes_dark_and_bright(self):
        levels = []
        s = small_settings()
        cls = MODE_BY_ID["breathing"]
        p = cls.defaults()
        p.update(color="#ffffff", rate=60.0, floor=0.0)    # une respiration par seconde
        mode = cls(ModeContext(s, p))
        mode.open()
        for _ in range(60):
            levels.append(float(mode.render(1 / 30)[0, 0]))
        self.assertLess(min(levels), 10)
        self.assertGreater(max(levels), 245)

    def test_gradient_static_when_not_animated(self):
        a, _ = self.render("gradient", frames=1, animated=False)
        b, _ = self.render("gradient", frames=30, animated=False)
        np.testing.assert_allclose(a, b)

    def test_comet_head_is_brightest_and_tail_fades(self):
        out, n = self.render("comet", frames=1, speed=0.0001, tail=0.5, path="loop", color="#ffffff")
        self.assertEqual(int(out[:, 0].argmax()), 0)
        self.assertGreater(out[:, 0].max(), 200)

    def test_fire_is_warm_never_blue(self):
        out, _ = self.render("fire", frames=60)
        self.assertTrue((out[:, 2] <= out[:, 0] + 1e-3).all())

    def test_fire_is_hotter_at_the_bottom(self):
        s = small_settings()
        cls = MODE_BY_ID["fire"]
        mode = cls(ModeContext(s, cls.defaults()))
        mode.open()
        pos = np.array(layout.led_positions(s))
        low, high = mode._base[pos[:, 1] > 0.9].mean(), mode._base[pos[:, 1] < 0.1].mean()
        self.assertGreater(low, high)

    def test_music_without_audio_is_dark_and_reports_status(self):
        import ambilight.modes.music as music

        class NoAudio:
            error = "audio indisponible (test)"

            def __init__(self, bands):
                self.bands = bands

            def start(self):
                return False

            def stop(self):
                pass

            def levels(self):
                return np.zeros(self.bands, np.float32)

        real = music.LoopbackAnalyzer
        music.LoopbackAnalyzer = NoAudio
        try:
            s = small_settings()
            mode = music.MusicMode(ModeContext(s, music.MusicMode.defaults()))
            mode.open()
            out = mode.render(1 / 30)
            self.assertEqual(float(np.asarray(out).max()), 0.0)
            self.assertIn("indisponible", mode.status)
        finally:
            music.LoopbackAnalyzer = real

    def test_music_spectrum_follows_the_levels(self):
        import ambilight.modes.music as music

        class Fixed:
            error = ""

            def __init__(self, bands):
                self.bands = bands

            def start(self):
                return True

            def stop(self):
                pass

            def levels(self):
                v = np.zeros(self.bands, np.float32)
                v[0] = 1.0                      # seulement les graves
                return v

        real = music.LoopbackAnalyzer
        music.LoopbackAnalyzer = Fixed
        try:
            s = small_settings()
            mode = music.MusicMode(ModeContext(s, music.MusicMode.defaults()))
            mode.open()
            out = np.asarray(mode.render(1 / 30))
            self.assertGreater(out[0].max(), 100)
            self.assertLess(out[-1].max(), 5)
        finally:
            music.LoopbackAnalyzer = real


class ColorUtils(unittest.TestCase):
    def test_hex(self):
        self.assertEqual(hex_to_rgb("#ff8000").tolist(), [255, 128, 0])

    def test_hsv_primaries(self):
        got = hsv_to_rgb(np.array([0, 1 / 3, 2 / 3]), 1.0, 1.0)
        np.testing.assert_allclose(got, [[255, 0, 0], [0, 255, 0], [0, 0, 255]], atol=1)
        np.testing.assert_allclose(hsv_to_rgb(0.5, 0.0, 1.0), [255, 255, 255], atol=1)


class AudioDsp(unittest.TestCase):
    RATE = 48000

    def tone(self, freq):
        t = np.arange(WINDOW) / self.RATE
        return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)

    def test_tone_lights_the_right_band(self):
        bands = 24
        edges = band_edges(self.RATE, bands)
        for freq in (100, 1000, 8000):
            levels = spectrum_bands(self.tone(freq), self.RATE, bands)
            expected = int(np.searchsorted(edges * self.RATE / WINDOW, freq, side="right") - 1)
            self.assertLessEqual(abs(int(levels.argmax()) - expected), 1, freq)
            self.assertGreater(levels.max(), 0.7)

    def test_silence_is_zero(self):
        self.assertEqual(float(spectrum_bands(np.zeros(WINDOW, np.float32), self.RATE, 24).max()), 0.0)


class StripStart(unittest.TestCase):
    def first_led_position(self, corner, clockwise):
        order, reverse = layout.strip_from_start(corner, clockwise)
        s = small_settings(side_order=order, reverse_strip=reverse)
        return layout.led_positions(s)[0], layout.led_positions(s)[1]

    def test_first_led_is_near_the_chosen_corner_and_direction_is_right(self):
        near = {"top-left": (0, 0), "top-right": (1, 0), "bottom-right": (1, 1), "bottom-left": (0, 1)}
        for corner, (cx, cy) in near.items():
            for clockwise in (True, False):
                (x0, y0), (x1, y1) = self.first_led_position(corner, clockwise)
                self.assertLess(abs(x0 - cx) + abs(y0 - cy), 0.5, (corner, clockwise))
        # haut-gauche, horaire : on part vers la droite le long du haut ; antihoraire : vers le bas le long de la gauche
        (x0, y0), (x1, y1) = self.first_led_position("top-left", True)
        self.assertGreater(x1, x0)
        (x0, y0), (x1, y1) = self.first_led_position("top-left", False)
        self.assertGreater(y1, y0)

    def test_describe_is_the_inverse(self):
        for corner in layout.CORNERS:
            for clockwise in (True, False):
                order, reverse = layout.strip_from_start(corner, clockwise)
                s = small_settings(side_order=order, reverse_strip=reverse)
                self.assertEqual(layout.describe_start(s), (corner, clockwise))
        s = small_settings(side_order=("top", "left", "right", "bottom"))
        self.assertIsNone(layout.describe_start(s))


class AppStateFile(unittest.TestCase):
    def test_round_trip_and_defaults_for_every_mode(self):
        state = AppState()
        self.assertEqual(set(state.modes), set(MODE_BY_ID))
        state.mode = "rainbow"
        state.set_param("rainbow", "speed", 0.4)
        state.brightness = 0.6
        with tempfile.TemporaryDirectory() as d:
            path = state.save(Path(d) / "app.json")
            loaded = AppState.load(path)
        self.assertEqual(loaded.mode, "rainbow")
        self.assertEqual(loaded.modes["rainbow"]["speed"], 0.4)
        self.assertEqual(loaded.brightness, 0.6)

    def test_corrupted_values_are_repaired_not_fatal(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "app.json"
            path.write_text(json.dumps({"mode": "inconnu", "brightness": "x", "theme": 7,
                                        "modes": {"solid": {"color": "rouge"}, "autre": {}}, "zzz": 1}),
                            encoding="utf-8")
            state = AppState.load(path)
            self.assertEqual(state.mode, "ambilight")
            self.assertEqual(state.brightness, 1.0)
            self.assertEqual(state.theme, "system")
            self.assertEqual(state.modes["solid"]["color"], MODE_BY_ID["solid"].defaults()["color"])
            path.write_text("{pas du json", encoding="utf-8")
            self.assertEqual(AppState.load(path).mode, "ambilight")

    def test_missing_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(AppState.load(Path(d) / "nope.json").mode, "ambilight")


if __name__ == "__main__":
    unittest.main()
