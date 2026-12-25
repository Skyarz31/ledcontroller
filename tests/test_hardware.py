"""Trame groupée, lecture du contrôleur, répartition des LED, envoi fluide et couleurs vives."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from ambilight import hardware, protocol
from ambilight.appstate import AppState
from ambilight.colors import Smoother, correct
from ambilight.config import Settings
from ambilight.controller import Controller, FrameSender
from ambilight.driver import SYNC_REFRESH, LedDriver
from ambilight.modes import AmbilightMode, ModeContext
from ambilight.transport import HidTransport, Transport
from tests.test_controller import Recorder, info_report, last_colors, sections


def sync_sections(frame):
    return [tuple(frame[6 + 5 * i:11 + 5 * i]) for i in range((len(frame) - 7) // 5)]


class SyncFrame(unittest.TestCase):
    def test_layout_matches_dx_light(self):
        """DX Light : "SC", longueur sur 2 octets, id, 128, sections de 5 octets, somme des octets modulo 256."""
        frame = protocol.build_sync_screen(7, [(1, 255, 0, 0, 1), (2, 0, 255, 0, 2)])
        self.assertEqual(frame[:2], b"SC")
        self.assertEqual(int.from_bytes(frame[2:4], "big"), len(frame))
        self.assertEqual((frame[4], frame[5]), (7, 128))
        self.assertEqual(frame[6:-1], bytes([1, 255, 0, 0, 1, 2, 0, 255, 0, 2]))
        self.assertEqual(frame[-1], sum(frame[:-1]) % 256)
        self.assertEqual(len(frame), 7 + 10)

    def test_big_frame_is_cut_into_consecutive_hid_reports(self):
        frame = protocol.build_sync_screen(1, [(i, i, i, i, i) for i in range(1, 64)])       # 63 LED : 322 octets
        reports = HidTransport.reports(frame)
        self.assertEqual(len(reports), 6)
        self.assertTrue(all(len(r) == 65 and r[0] == 0 for r in reports))
        self.assertEqual(b"".join(r[1:] for r in reports).rstrip(b"\x00")[:len(frame)], frame)

    def test_invalid_sections_are_refused(self):
        with self.assertRaises(ValueError):
            protocol.build_sync_screen(1, [])
        with self.assertRaises(ValueError):
            protocol.build_sync_screen(1, [(1, 256, 0, 0, 1)])
        with self.assertRaises(ValueError):
            protocol.build_sync_screen(0, [(1, 0, 0, 0, 1)])


class Runs(unittest.TestCase):
    def test_equal_neighbours_share_a_section_and_nothing_is_skipped(self):
        colors = [(9, 9, 9)] * 3 + [(0, 0, 0)] * 2 + [(1, 2, 3)]
        self.assertEqual(protocol.merge_runs(colors),
                         [(1, 9, 9, 9, 3), (4, 0, 0, 0, 5), (6, 1, 2, 3, 6)])

    def test_sections_are_contiguous_from_led_1_to_the_last(self):
        rng = np.random.default_rng(1)
        colors = rng.integers(0, 4, size=(63, 3))
        got = protocol.merge_runs(colors)
        self.assertEqual(got[0][0], 1)
        self.assertEqual(got[-1][4], 63)
        for a, b in zip(got, got[1:]):
            self.assertEqual(b[0], a[4] + 1)

    def test_tolerance_merges_near_identical_colors(self):
        colors = [(100, 100, 100), (101, 100, 99), (140, 100, 100)]
        self.assertEqual(len(protocol.merge_runs(colors, tolerance=0)), 3)
        self.assertEqual(len(protocol.merge_runs(colors, tolerance=2)), 2)


class DeviceInfo(unittest.TestCase):
    def test_reading_the_real_reply_layout(self):
        info = protocol.parse_device_info(info_report(5, lamps=63, version=(1, 8, 2)))
        self.assertEqual((info["product"], info["display_size"], info["lamps"], info["version"]),
                         ("000603", 27, 63, (1, 8, 2)))
        self.assertEqual(info["uuid"], "cdab472f2ebd4298")

    def test_garbage_is_not_a_reply(self):
        self.assertIsNone(protocol.parse_device_info(b""))
        self.assertIsNone(protocol.parse_device_info(bytes(64)))

    def test_read_controller_info_asks_command_130_and_decodes(self):
        rec = Recorder(lamps=63)
        asked = []
        original = rec.request
        rec.request = lambda frame, timeout=0.6: (asked.append(frame), original(frame, timeout))[1]
        info = hardware.read_controller_info(rec, frame_id=9)
        self.assertEqual(asked[0], protocol.build_read_device_info(9))
        self.assertEqual(asked[0][4], 130)
        self.assertEqual((info.lamps, info.version_text, info.sync_frames), (63, "1.8.2", True))

    def test_no_answer_or_absurd_answer_gives_none(self):
        self.assertIsNone(hardware.read_controller_info(Recorder(lamps=None)))
        self.assertIsNone(hardware.read_controller_info(Recorder(lamps=0)))

    def test_grouped_frames_need_firmware_above_1_0_2(self):
        make = lambda v: hardware.ControllerInfo("000603", 27, 63, "x", v)
        self.assertFalse(make((1, 0, 2)).sync_frames)
        self.assertTrue(make((1, 0, 3)).sync_frames)
        self.assertTrue(make((1, 8, 2)).sync_frames)


class Layout(unittest.TestCase):
    def test_63_leds_on_a_27_inch_screen_are_29_17_17(self):
        self.assertEqual(hardware.split_leds(63, 3, 27, "000603"), {"top": 29, "right": 17, "bottom": 0, "left": 17})

    def test_totals_always_match_whatever_the_ratio(self):
        for lamps in (30, 50, 63, 100, 144, 254):
            for edges in (3, 4):
                for aspect in (16 / 9, 21 / 9, 4 / 3, 9 / 16):
                    sides = hardware.split_leds(lamps, edges, aspect=aspect)
                    self.assertEqual(sum(sides.values()), lamps, (lamps, edges, aspect))
                    self.assertTrue(all(v >= 0 for v in sides.values()))
                    self.assertEqual(sides["bottom"] == 0, edges == 3)

    def test_suggested_strip_starts_bottom_right_and_goes_up_like_dx_light(self):
        info = hardware.ControllerInfo("000603", 27, 63, "x", (1, 8, 2))
        profile = {"product": "000603", "lamps": 63, "edges": 3, "method": 1, "wire_map": "RGB", "display_size": 27}
        s = Settings(**hardware.suggest_settings(info, profile)).validate()
        self.assertEqual(s.total_leds, 63)
        from ambilight import layout
        order = [side for side, _ in layout.led_map(s)]
        self.assertEqual(order[0], "right")                       # LED 1 : côté droit, en bas...
        self.assertEqual(layout.led_positions(s)[0][0], 1.0)
        self.assertGreater(layout.led_positions(s)[0][1], 0.9)    # ...tout en bas
        self.assertEqual(layout.led_positions(s)[16][1] < layout.led_positions(s)[0][1], True)   # puis ça monte
        self.assertEqual(order[17], "top")                        # le haut se lit de droite à gauche
        self.assertGreater(layout.led_positions(s)[17][0], layout.led_positions(s)[18][0])
        self.assertEqual(order[-1], "left")                       # et la bande finit en descendant à gauche
        self.assertLess(layout.led_positions(s)[-2][1], layout.led_positions(s)[-1][1])

    def test_other_installation_method_and_wire_map(self):
        info = hardware.ControllerInfo("000603", 27, 63, "x", (1, 8, 2))
        got = hardware.suggest_settings(info, {"method": 0, "wire_map": "GRB", "edges": 3})
        self.assertEqual(got["color_order"], "GRB")
        from ambilight import layout
        self.assertEqual(layout.describe_start(Settings(**got).validate()), ("bottom-left", True))

    def test_color_order_is_left_alone_when_dx_light_does_not_give_one(self):
        """« Détecter et appliquer » ne doit pas écraser l'ordre choisi par l'utilisateur."""
        info = hardware.ControllerInfo("000603", 27, 63, "", (1, 0, 6))
        for profile in (None, {}, {"wire_map": ""}, {"wire_map": "RGX"}):
            self.assertNotIn("color_order", hardware.suggest_settings(info, profile))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.json"
            path.write_text(json.dumps({"devices": [{"id": "000603", "type": "hid", "lampsAmount": 63}]}), encoding="utf-8")
            self.assertNotIn("color_order", hardware.suggest_settings(info, hardware.dx_light_profile(path)))

    def test_nothing_known_gives_no_suggestion(self):
        self.assertIsNone(hardware.suggest_settings(None, None))

    def test_dx_light_profile_is_read_from_its_config_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.json"
            path.write_text(json.dumps({"devices": [
                {"id": "000603", "type": "hid", "lampsAmount": 63, "edgeNumber": 3, "installationMethod": 1,
                 "wireMap": "rgb", "displaySize": 27, "productType": "light"}]}), encoding="utf-8")
            self.assertEqual(hardware.dx_light_profile(path), {
                "product": "000603", "lamps": 63, "edges": 3, "method": 1, "wire_map": "RGB", "display_size": 27})
            self.assertIsNone(hardware.dx_light_profile(Path(d) / "absent.json"))
            path.write_text("pas du json", encoding="utf-8")
            self.assertIsNone(hardware.dx_light_profile(path))


class DriverSync(unittest.TestCase):
    def make(self, **kw):
        self.clock = [0.0]
        self.rec = Recorder()
        return LedDriver(self.rec, clock=lambda: self.clock[0], sleep=lambda s: None, sync_frames=True, **kw)

    def test_one_frame_for_the_whole_image(self):
        driver = self.make()
        driver.send(np.array([[255, 0, 0]] * 40 + [[0, 0, 255]] * 23, dtype=np.uint8))
        self.assertEqual(len(self.rec.frames), 1)
        frame = self.rec.frames[0]
        self.assertEqual(frame[:2], b"SC")
        self.assertEqual([tuple(frame[6 + 5 * i:11 + 5 * i]) for i in range(2)],
                         [(1, 255, 0, 0, 40), (41, 0, 0, 255, 63)])

    def test_unchanged_image_is_resent_only_as_a_refresh(self):
        driver = self.make()
        image = np.full((10, 3), 80, dtype=np.uint8)
        driver.send(image)
        self.clock[0] += SYNC_REFRESH / 2
        self.assertEqual(driver.send(image), 0)
        self.clock[0] += SYNC_REFRESH
        self.assertGreater(driver.send(image), 0)
        self.assertEqual(len(self.rec.frames), 2)

    def test_any_change_is_sent_at_once_in_full(self):
        driver = self.make()
        image = np.zeros((10, 3), dtype=np.uint8)
        driver.send(image)
        image[4] = (1, 2, 3)
        driver.send(image)
        self.assertEqual(len(self.rec.frames), 2)
        self.assertEqual(sync_sections(self.rec.frames[1]), [(1, 0, 0, 0, 4), (5, 1, 2, 3, 5), (6, 0, 0, 0, 10)])

    def test_missing_leds_are_switched_off_instead_of_staying_frozen(self):
        driver = self.make(lamps=63)
        driver.send(np.full((9, 3), 200, dtype=np.uint8))
        self.assertEqual(sync_sections(self.rec.frames[0]), [(1, 200, 200, 200, 9), (10, 0, 0, 0, 63)])

    def test_a_failed_write_forces_a_full_resend(self):
        driver = self.make()
        image = np.full((4, 3), 9, dtype=np.uint8)
        driver.send(image)
        self.rec.fail = True
        with self.assertRaises(OSError):
            driver.send(image + 1)
        self.rec.fail = False
        self.assertGreater(driver.send(image + 1), 0)


class ControllerLink(unittest.TestCase):
    def setUp(self):
        os.environ.pop("LEDCONTROLLER_NO_DEVICE", None)
        self.settings = Settings(leds_top=4, leds_right=2, leds_bottom=4, leds_left=2, packet_delay=0).validate()
        self.state = AppState()
        self.state.modes["solid"]["color"] = "#ff0000"
        self.now = 50.0

    def controller(self, rec, **kw):
        return Controller(self.settings, self.state.modes, mode="solid", open_fn=lambda s: rec, lock_fn=lambda: False, **kw)

    def run_ticks(self, ctl, seconds, dt=1 / 30):
        for _ in range(int(seconds / dt)):
            self.now += dt
            ctl._tick(self.now, dt)

    def test_recent_firmware_gets_grouped_frames_and_the_real_led_count(self):
        rec = Recorder(lamps=20, version=(1, 8, 2))
        ctl = self.controller(rec)
        ctl.set_power(True)
        self.run_ticks(ctl, 1.0)
        self.assertEqual(ctl.lamps, 20)
        self.assertIn("20 LED", ctl.status.device)
        sc = [f for f in rec.frames if f[:2] == b"SC"]
        self.assertTrue(sc)
        self.assertEqual(sync_sections(sc[-1]), [(1, 255, 0, 0, 12), (13, 0, 0, 0, 20)])    # 12 LED réglées + 8 éteintes

    def test_old_firmware_keeps_the_section_frames(self):
        rec = Recorder(lamps=20, version=(1, 0, 2))
        ctl = self.controller(rec)
        ctl.set_power(True)
        self.run_ticks(ctl, 1.0)
        self.assertTrue(rec.frames)
        self.assertTrue(all(f[:2] == b"RB" for f in rec.frames))

    def test_silent_controller_falls_back_to_sections(self):
        rec = Recorder(lamps=None)
        ctl = self.controller(rec)
        ctl.set_power(True)
        self.run_ticks(ctl, 1.0)
        self.assertIsNone(ctl.info)
        self.assertTrue(all(f[:2] == b"RB" for f in rec.frames))

    def test_frame_format_can_be_forced(self):
        self.settings.frame_format = "sections"
        rec = Recorder(lamps=20)
        ctl = self.controller(rec)
        ctl.set_power(True)
        self.run_ticks(ctl, 0.5)
        self.assertTrue(all(f[:2] == b"RB" for f in rec.frames))

    def test_info_callback_fires_once_per_connection(self):
        seen = []
        ctl = self.controller(Recorder(lamps=63), on_info=seen.append)
        ctl.set_power(True)
        self.run_ticks(ctl, 1.0)
        self.assertEqual([i.lamps for i in seen], [63])

    def test_changing_the_strip_does_not_reconnect(self):
        rec = Recorder(lamps=63)
        ctl = self.controller(rec)
        ctl.set_power(True)
        self.run_ticks(ctl, 0.5)
        asked = rec.frames_asked
        self.settings.leds_top = 6
        ctl.apply_hardware(reconnect=False)
        self.run_ticks(ctl, 0.5)
        self.assertEqual(rec.frames_asked, asked)                  # pas de nouvelle interrogation
        self.assertFalse(rec.closed)
        ctl.apply_hardware(reconnect=True)
        self.run_ticks(ctl, 0.5)
        self.assertTrue(rec.closed)

    def test_blocked_usb_open_is_reported_instead_of_freezing_silently(self):
        from ambilight import controller as ctl_module
        gate = __import__("threading").Event()
        self.addCleanup(gate.set)
        rec = Recorder(lamps=20)
        ctl = Controller(self.settings, self.state.modes, mode="solid",
                         open_fn=lambda s: (gate.wait(5), rec)[1], lock_fn=lambda: False)
        old = ctl_module.OPEN_TIMEOUT
        ctl_module.OPEN_TIMEOUT = 0.0
        self.addCleanup(setattr, ctl_module, "OPEN_TIMEOUT", old)
        ctl.set_power(True)
        started = time.monotonic()
        self.run_ticks(ctl, 0.3)
        self.assertLess(time.monotonic() - started, 3)             # la boucle n'est pas figée par l'ouverture
        self.assertEqual(ctl.status.message, ctl_module.HUNG_MESSAGE)
        self.assertFalse(ctl.status.connected)
        gate.set()                                                 # Windows se débloque : on se connecte tout seul
        time.sleep(0.1)
        self.run_ticks(ctl, 0.5)
        self.assertTrue(ctl.status.connected)
        self.assertEqual(ctl.status.message, "")

    def test_a_write_stuck_for_seconds_drops_the_link(self):
        from ambilight import controller as ctl_module
        rec = Recorder(lamps=12)
        ctl = self.controller(rec, threaded_send=True)
        ctl.set_power(True)
        self.run_ticks(ctl, 0.4)
        stuck = __import__("threading").Event()
        self.addCleanup(stuck.set)
        original = rec.write
        rec.write = lambda frame: (stuck.wait(5), original(frame))[1]
        old = ctl_module.SEND_STALL
        ctl_module.SEND_STALL = 0.05
        self.addCleanup(setattr, ctl_module, "SEND_STALL", old)
        self.run_ticks(ctl, 0.5)
        time.sleep(0.2)
        self.run_ticks(ctl, 0.2)
        self.assertFalse(ctl.status.connected)
        self.assertEqual(ctl.status.message, ctl_module.HUNG_MESSAGE)
        stuck.set()

    def test_threaded_sender_delivers_only_the_latest_frame_and_goes_idle(self):
        sent = []
        release = __import__("threading").Event()

        def slow_send(frame):
            release.wait(2)
            sent.append(int(frame[0, 0]))

        sender = FrameSender(slow_send)
        try:
            for value in range(5):
                sender.submit(np.full((3, 3), value, dtype=np.uint8))
                time.sleep(0.01)
            release.set()
            sender.wait_idle(2)
            self.assertEqual(sent[-1], 4)
            self.assertLessEqual(len(sent), 2)                    # les images périmées ont été sautées
        finally:
            sender.close()

    def test_threaded_controller_sends_and_turns_off_cleanly(self):
        rec = Recorder(lamps=12)
        ctl = self.controller(rec, threaded_send=True)
        ctl.set_power(True)
        self.run_ticks(ctl, 0.8)
        ctl._wait_sender()
        self.assertTrue(any(f[:2] == b"SC" for f in rec.frames))
        ctl.set_power(False)
        self.run_ticks(ctl, 1.0)
        self.assertEqual(sections(rec.frames[-1]), [(1, 0, 0, 0, 254)])
        ctl._close_sender()

    def test_sender_error_drops_the_link_and_reconnects(self):
        rec = Recorder(lamps=12)
        ctl = self.controller(rec, threaded_send=True)
        ctl.set_power(True)
        self.run_ticks(ctl, 0.5)
        rec.fail = True
        self.run_ticks(ctl, 0.5)
        time.sleep(0.1)
        self.run_ticks(ctl, 0.2)
        self.assertFalse(ctl.status.connected)
        rec.fail = False
        self.now += 5
        self.run_ticks(ctl, 0.5)
        self.assertTrue(ctl.status.connected)
        ctl._close_sender()


class VividColors(unittest.TestCase):
    def test_default_pipeline_no_longer_darkens_mid_tones(self):
        s = Settings().validate()
        out = correct(np.array([[128.0, 128.0, 128.0], [200, 60, 60]], dtype=np.float32), s)
        self.assertEqual(out[0].tolist(), [128, 128, 128])        # avant (gamma 2.2 + balance) : [56, 51, 39]
        self.assertGreater(int(out[1][0]) - int(out[1][1]), 140)  # le rouge est plus pur qu'avant

    def test_saturation_makes_colors_more_vivid(self):
        base = Settings(saturation=1.0).validate()
        vivid = Settings(saturation=2.0).validate()
        px = np.array([[200.0, 120.0, 90.0]], dtype=np.float32)
        a, b = correct(px, base)[0].astype(int), correct(px, vivid)[0].astype(int)
        self.assertGreater(b.max() - b.min(), a.max() - a.min())

    def test_a_slightly_warm_white_does_not_turn_yellow(self):
        """Un blanc crème (255, 245, 225) est à peine teinté : saturé à fond, il virait au jaune franc."""
        s = Settings(saturation=2.0).validate()
        out = correct(np.array([[255.0, 245.0, 225.0], [128.0, 126.0, 120.0]], dtype=np.float32), s).astype(int)
        self.assertLess(out[0][0] - out[0][2], 80)
        self.assertLess(out[1][0] - out[1][2], 30)
        red = correct(np.array([[200.0, 60.0, 60.0]], dtype=np.float32), s).astype(int)[0]
        self.assertGreater(red[0] - red[1], 140)                  # une vraie couleur reste, elle, bien saturée

    def test_smoothing_lasts_the_same_time_at_any_frame_rate(self):
        def settle_time(fps):
            sm = Smoother()
            sm.update(np.zeros((1, 3)), 0.5, 1 / fps)
            t = 0.0
            while True:
                t += 1 / fps
                if sm.update(np.full((1, 3), 100.0), 0.5, 1 / fps)[0, 0] >= 50:
                    return t
        self.assertAlmostEqual(settle_time(30), settle_time(120), delta=0.04)

    def test_old_defaults_are_migrated_but_choices_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "app.json"
            old = {"mode": "ambilight", "modes": {"ambilight": {
                "smoothing": 0.5, "saturation": 1.35, "wb_g": 0.92, "wb_b": 0.5, "gamma": 2.2}}}
            path.write_text(json.dumps(old), encoding="utf-8")
            state = AppState.load(path)
            got = state.modes["ambilight"]
            self.assertEqual((got["saturation"], got["gamma"], got["wb_g"], got["smoothing"]), (1.6, 1.0, 1.0, 0.4))
            self.assertEqual(got["wb_b"], 0.5)                     # réglé à la main : on n'y touche pas
            state.modes["ambilight"]["saturation"] = 1.35          # choisi après la migration : conservé
            state.save(path)
            self.assertEqual(AppState.load(path).modes["ambilight"]["saturation"], 1.35)


class AmbilightStability(unittest.TestCase):
    def mode(self, **params):
        s = Settings(leds_top=4, leds_right=0, leds_bottom=0, leds_left=0, pixel_step=1).validate()
        values = AmbilightMode.defaults()
        values.update(smoothing=0.0, saturation=1.0, **params)
        self.frame = np.zeros((100, 100, 4), dtype=np.uint8)
        grab = lambda region: self.frame[region[1]:region[1] + region[3], region[0]:region[0] + region[2]]
        mode = AmbilightMode(ModeContext(s, values, grab, (100, 100)))
        mode.open()
        self.addCleanup(mode.close)
        return mode

    def test_typing_noise_does_not_make_leds_tremble(self):
        mode = self.mode(steady=3.0, black_below=0.0)
        self.frame[:, :] = (120, 120, 120, 255)
        first = mode.render(0.03).copy()
        self.frame[:, :] = (122, 121, 120, 255)                   # une petite variation, comme un caractère qui s'affiche
        np.testing.assert_array_equal(mode.render(0.03), first)
        self.frame[:, :] = (120, 120, 160, 255)                   # un vrai changement (le rouge monte ; l'ordre est BGRA)
        self.assertGreater(mode.render(0.03)[0, 0], first[0, 0])

    def test_near_black_stays_black(self):
        mode = self.mode(steady=0.0, black_below=10.0)
        self.frame[:, :] = (6, 8, 4, 255)
        self.assertEqual(mode.render(0.03).tolist(), [[0, 0, 0]] * 4)
        self.frame[:, :] = (30, 8, 4, 255)
        self.assertGreater(mode.render(0.03)[0, 0], 0)

    def test_going_to_black_is_never_held_back(self):
        mode = self.mode(steady=12.0, black_below=0.0)
        self.frame[:, :] = (8, 8, 8, 255)
        mode.render(0.03)
        self.frame[:, :] = (0, 0, 0, 255)
        self.assertEqual(mode.render(0.03).tolist(), [[0, 0, 0]] * 4)


if __name__ == "__main__":
    unittest.main()
