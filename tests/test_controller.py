import os
import unittest

from ambilight import system
from ambilight.appstate import AppState
from ambilight.config import Settings
from ambilight.controller import RECONNECT_EVERY, Controller, TestPattern
from ambilight.hardware import ControllerInfo
from ambilight import protocol
from ambilight.transport import Transport, TransportError


def info_report(frame_id, lamps=20, version=(1, 8, 2), product="000603", display=27):
    """Réponse du contrôleur à readDeviceInfo, comme DX Light la décode (octets 5-7, 8, 11, 12-19, 21-23)."""
    report = bytearray(64)
    report[:5] = b"RB" + bytes([30, frame_id, 130])
    report[5:8] = bytes.fromhex(product)
    report[8] = display
    report[11] = lamps
    report[12:20] = bytes.fromhex("cdab472f2ebd4298")
    report[21:24] = bytes(version)
    return bytes(report)


class Recorder(Transport):
    description = "faux contrôleur"

    def __init__(self, lamps=None, version=(1, 8, 2)):
        self.frames = []
        self.closed = False
        self.fail = False
        self.lamps, self.version = lamps, version      # None : le contrôleur ne répond pas aux questions

    def request(self, frame, timeout=0.6):
        self.frames_asked = getattr(self, "frames_asked", 0) + 1
        return None if self.lamps is None else info_report(frame[3], self.lamps, self.version)

    def write(self, frame):
        if self.fail:
            raise OSError("débranché")
        self.frames.append(frame)

    def close(self):
        self.closed = True


def sections(frame):
    data = frame[5:-1]
    return [tuple(data[i:i + 5]) for i in range(0, len(data), 5)]


def last_colors(rec, n):
    """Couleur de chaque LED d'après toutes les trames envoyées."""
    colors = {}
    for frame in rec.frames:
        for start, r, g, b, end in sections(frame):
            for led in range(start, min(end, n) + 1):
                colors[led] = (r, g, b)
    return colors


class ControllerTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("LEDCONTROLLER_NO_DEVICE", None)
        self.settings = Settings(leds_top=4, leds_right=2, leds_bottom=4, leds_left=2, packet_delay=0).validate()
        self.state = AppState()
        self.state.modes["solid"]["color"] = "#ff0000"
        self.rec = Recorder()
        self.locked = False
        self.ctl = Controller(self.settings, self.state.modes, mode="solid", brightness=1.0,
                              open_fn=lambda s: self.rec, lock_fn=lambda: self.locked)
        self.now = 100.0

    def run_ticks(self, seconds, dt=1 / 30):
        for _ in range(int(seconds / dt)):
            self.now += dt
            self.ctl._tick(self.now, dt)

    def test_power_on_fades_up_to_the_mode_color(self):
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.assertTrue(self.ctl.status.connected)
        self.assertEqual(last_colors(self.rec, 12)[1], (255, 0, 0))
        self.assertEqual(self.ctl.last_frame[0].tolist(), [255, 0, 0])

    def test_master_brightness_scales_output(self):
        self.ctl.brightness = 0.5
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.assertEqual(last_colors(self.rec, 12)[1], (128, 0, 0))

    def test_color_order_is_applied_on_the_wire(self):
        self.settings.color_order = "GRB"
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.assertEqual(last_colors(self.rec, 12)[1], (0, 255, 0))      # rouge envoyé en G, R, B

    def test_power_off_sends_the_off_frame_once(self):
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.ctl.set_power(False)
        self.run_ticks(1.0)
        off = [f for f in self.rec.frames if sections(f) == [(1, 0, 0, 0, 254)]]
        self.assertEqual(len(off), 1)
        self.assertIsNone(self.ctl.last_frame)
        before = len(self.rec.frames)
        self.run_ticks(1.0)
        self.assertEqual(len(self.rec.frames), before)                    # plus rien n'est envoyé

    def test_lock_turns_leds_off_and_unlock_restores(self):
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.locked = True
        self.run_ticks(2.0)
        self.assertTrue(self.ctl.status.locked)
        self.assertIn((1, 0, 0, 0, 254), [s for f in self.rec.frames for s in sections(f)])
        self.locked = False
        self.run_ticks(2.0)
        self.assertEqual(last_colors(self.rec, 12)[1], (255, 0, 0))

    def test_lock_is_ignored_when_option_is_off(self):
        self.ctl.off_on_lock = False
        self.locked = True
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.assertEqual(last_colors(self.rec, 12)[1], (255, 0, 0))

    def test_missing_device_is_reported_then_found(self):
        attempts = []

        def open_fn(settings):
            attempts.append(1)
            if len(attempts) < 3:
                raise TransportError("contrôleur introuvable")
            return self.rec

        self.ctl._open_fn = open_fn
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.assertFalse(self.ctl.status.connected)
        self.assertIn("introuvable", self.ctl.status.message)
        self.assertIsNotNone(self.ctl.last_frame)                        # l'aperçu continue sans matériel
        self.run_ticks(RECONNECT_EVERY * 3)
        self.assertTrue(self.ctl.status.connected)
        self.assertEqual(self.ctl.status.message, "")

    def test_write_failure_drops_and_reconnects(self):
        self.ctl.set_power(True)
        self.run_ticks(0.5)
        self.rec.fail = True
        self.state.modes["solid"]["color"] = "#00ff00"                    # force un nouvel envoi
        self.run_ticks(0.5)
        self.assertFalse(self.ctl.status.connected)
        self.assertTrue(self.rec.closed)
        self.rec.fail, self.rec.closed = False, False
        self.run_ticks(RECONNECT_EVERY + 1)
        self.assertTrue(self.ctl.status.connected)
        self.assertEqual(last_colors(self.rec, 12)[1], (0, 255, 0))

    def test_changing_mode_switches_output(self):
        self.ctl.set_power(True)
        self.run_ticks(0.6)
        self.state.modes["solid"]["color"] = "#0000ff"
        self.ctl.set_mode("solid")
        self.run_ticks(0.3)
        self.assertEqual(last_colors(self.rec, 12)[1], (0, 0, 255))
        self.ctl.set_mode("rainbow")
        self.run_ticks(0.3)
        self.assertEqual(self.ctl._mode.id, "rainbow")

    def test_failing_mode_is_reported_and_retried(self):
        from ambilight.modes import MODE_BY_ID
        calls = []
        cls = MODE_BY_ID["solid"]
        original = cls.render

        def broken(self, dt):
            calls.append(1)
            raise RuntimeError("capture impossible")

        cls.render = broken
        try:
            self.ctl.set_power(True)
            self.run_ticks(0.5)
            self.assertIn("capture impossible", self.ctl.status.message)
            self.assertEqual(len(calls), 1)                               # pas de boucle folle
        finally:
            cls.render = original
        self.run_ticks(3.0)
        self.assertEqual(self.ctl.status.message, "")
        self.assertEqual(last_colors(self.rec, 12)[1], (255, 0, 0))

    def test_apply_hardware_reopens_with_new_layout(self):
        self.ctl.set_power(True)
        self.run_ticks(0.6)
        self.settings.leds_top = 10
        self.ctl.apply_hardware()
        self.run_ticks(0.6)
        self.assertEqual(self.ctl.last_frame.shape[0], 18)

    def test_color_test_stays_on_until_stopped(self):
        self.ctl.run_test("solid", (255, 0, 0))
        self.run_ticks(10.0)                                   # bien plus que les 1,2 s d'avant
        self.assertTrue(self.ctl.testing)
        self.assertEqual(set(last_colors(self.rec, 12).values()), {(255, 0, 0)})
        self.ctl.run_test("solid", (0, 0, 255))                # un autre bouton remplace la couleur
        self.run_ticks(0.5)
        self.assertEqual(set(last_colors(self.rec, 12).values()), {(0, 0, 255)})
        self.ctl.stop_test()
        self.run_ticks(0.5)
        self.assertFalse(self.ctl.testing)
        self.assertEqual(sections(self.rec.frames[-1]), [(1, 0, 0, 0, 254)])        # éteint : le mode n'était pas allumé

    def test_stopping_a_test_resumes_the_running_mode(self):
        self.ctl.set_power(True)
        self.run_ticks(1.0)
        self.ctl.run_test("solid", (0, 255, 0))
        self.run_ticks(0.5)
        self.ctl.stop_test()
        self.run_ticks(1.0)
        self.assertEqual(set(last_colors(self.rec, 12).values()), {(255, 0, 0)})      # retour au mode « Couleur »

    def test_marker_test_lights_the_requested_led_over_the_whole_controller(self):
        self.rec.lamps, self.rec.version = 20, (1, 0, 0)       # le contrôleur a 20 LED, pas 12 (ancien micrologiciel : sections)
        self.ctl.run_test("marker", index=15)
        self.run_ticks(0.3)
        colors = last_colors(self.rec, 20)
        self.assertEqual(colors[15], (255, 255, 255))
        self.assertEqual(colors[1], (255, 0, 0))
        self.assertEqual(colors[14], (0, 0, 0))
        self.assertEqual(len(self.ctl.test.render(0)), 20)

    def test_demo_mode_never_touches_hardware(self):
        os.environ["LEDCONTROLLER_NO_DEVICE"] = "1"
        try:
            self.ctl.set_power(True)
            self.run_ticks(1.0)
        finally:
            del os.environ["LEDCONTROLLER_NO_DEVICE"]
        self.assertEqual(self.rec.frames, [])
        self.assertIsNotNone(self.ctl.last_frame)
        self.assertIn("démo", self.ctl.status.device)

    def test_thread_start_and_shutdown_turns_leds_off(self):
        self.ctl.set_power(True)
        self.ctl.start()
        import time
        time.sleep(0.8)
        self.ctl.shutdown(turn_off=True)
        self.assertTrue(self.rec.closed)
        self.assertEqual(sections(self.rec.frames[-1]), [(1, 0, 0, 0, 254)])


class TestPatternTests(unittest.TestCase):
    def test_chase_loops_forever_and_keeps_led_1_red(self):
        pattern = TestPattern("chase", 5)
        heads = set()
        for _ in range(200):                                    # 10 s : plusieurs tours
            frame = pattern.render(0.05)
            heads.add(int(frame[:, 1].argmax()) if frame[:, 1].max() == 255 else -1)
        self.assertTrue({0, 1, 2, 3, 4} <= heads)
        self.assertEqual(frame[0].tolist(), [255, 0, 0] if frame[:, 1].argmax() != 0 else [255, 255, 255])

    def test_marker_and_solid_patterns(self):
        self.assertEqual(TestPattern("solid", 3, (1, 2, 3)).render(0).tolist(), [[1, 2, 3]] * 3)
        frame = TestPattern("marker", 4, index=3).render(0)
        self.assertEqual(frame.tolist(), [[255, 0, 0], [0, 0, 0], [255, 255, 255], [0, 0, 0]])
        with self.assertRaises(ValueError):
            TestPattern("inconnu", 3)


class SystemTests(unittest.TestCase):
    KEY = r"Software\LedControllerTest\Run"

    def tearDown(self):
        import winreg
        for sub in (self.KEY, r"Software\LedControllerTest"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass

    def test_launch_at_login_lifecycle(self):
        self.assertEqual(system.launch_at_login_status(self.KEY), "off")
        system.set_launch_at_login(True, r'"C:\Apps\Led.exe" --background', self.KEY)
        self.assertEqual(system.launch_at_login_command(self.KEY), r'"C:\Apps\Led.exe" --background')
        self.assertEqual(system.launch_at_login_status(self.KEY, r'"C:\Apps\Led.exe" --background'), "ok")
        self.assertEqual(system.launch_at_login_status(self.KEY, r'"D:\Ailleurs\Led.exe" --background'), "stale")
        system.set_launch_at_login(False, key_path=self.KEY)
        self.assertEqual(system.launch_at_login_status(self.KEY), "off")
        system.set_launch_at_login(False, key_path=self.KEY)        # idempotent

    def test_lock_probe_returns_a_bool(self):
        self.assertIsInstance(system.is_session_locked(), bool)

    def test_process_listing_sees_us_and_dx_light_pattern(self):
        self.assertIn(os.getpid(), [pid for pid, _ in system.running_processes()])
        for name in ("DX Light.exe", "DXLight.exe", "dx_light.exe", "Robobloq.exe"):
            self.assertTrue(system.DX_LIGHT_RE.search(name), name)
        self.assertFalse(system.DX_LIGHT_RE.search("explorer.exe"))


if __name__ == "__main__":
    unittest.main()
