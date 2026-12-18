import unittest

from ambilight import protocol
from ambilight.driver import LedDriver
from ambilight.transport import HidTransport, Transport, select_hid_paths

import numpy as np

# Trame de référence tirée de DX Light 3.11 : setSectionLED([1,255,0,0,1,2,0,255,0,2]), id = 1
REFERENCE_HEX = "524210018601ff0000010200ff00022f"


class ReferenceFrame(unittest.TestCase):
    def test_reference_frame_matches_dx_light(self):
        frame = protocol.build_set_section_led(1, [(1, 255, 0, 0, 1), (2, 0, 255, 0, 2)])
        self.assertEqual(frame.hex(), REFERENCE_HEX)

    def test_reference_frame_from_raw_data(self):
        data = bytes([1, 255, 0, 0, 1, 2, 0, 255, 0, 2])
        frame = protocol.build_frame(1, protocol.CMD_SET_SECTION_LED, data)
        self.assertEqual(frame.hex(), REFERENCE_HEX)

    def test_structure(self):
        frame = bytes.fromhex(REFERENCE_HEX)
        self.assertEqual(frame[:2], b"RB")
        self.assertEqual(frame[2], len(frame))          # longueur totale
        self.assertEqual(frame[3], 1)                   # id
        self.assertEqual(frame[4], 134)                 # commande
        self.assertEqual(frame[-1], sum(frame[:-1]) % 256)


class Framing(unittest.TestCase):
    def test_checksum_wraps_modulo_256(self):
        self.assertEqual(protocol.checksum(bytes([200, 100])), 44)

    def test_id_counter_cycles_1_to_254(self):
        ids = protocol.IdCounter()
        seq = [ids.next() for _ in range(256)]
        self.assertEqual(seq[0], 1)
        self.assertEqual(seq[253], 254)
        self.assertEqual(seq[254], 1)
        self.assertEqual(min(seq), 1)
        self.assertEqual(max(seq), 254)

    def test_off_frame_is_single_section_to_254(self):
        frame = protocol.off_frame(7)
        self.assertEqual(frame[3], 7)
        self.assertEqual(frame[5:10], bytes([1, 0, 0, 0, 254]))
        self.assertEqual(frame[-1], sum(frame[:-1]) % 256)

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            protocol.build_set_section_led(0, [(1, 0, 0, 0, 1)])
        with self.assertRaises(ValueError):
            protocol.build_set_section_led(1, [(1, 256, 0, 0, 1)])
        with self.assertRaises(ValueError):
            protocol.build_set_section_led(1, [(1, 0, 0, 0, 1)] * 12)

    def test_full_packet_fits_in_hid_report(self):
        frame = protocol.build_set_section_led(1, [(i, 1, 2, 3, i) for i in range(1, 12)])
        self.assertLessEqual(len(frame), 64)

    def test_hid_report_is_64_bytes_with_leading_zero(self):
        report = HidTransport.report(bytes.fromhex(REFERENCE_HEX))
        self.assertEqual(len(report), 65)
        self.assertEqual(report[0], 0)
        self.assertEqual(report[1:17].hex(), REFERENCE_HEX)
        self.assertEqual(set(report[17:]), {0})


class HidSelection(unittest.TestCase):
    def test_keyboard_interface_is_skipped_and_vendor_comes_first(self):
        infos = [
            {"path": b"kbd", "usage_page": 1, "usage": 6, "interface_number": 1},
            {"path": b"vendor", "usage_page": 0xFF00, "usage": 1, "interface_number": 0},
        ]
        self.assertEqual(select_hid_paths(infos), [b"vendor"])


class FakeTransport(Transport):
    def __init__(self):
        self.frames = []

    def write(self, frame):
        self.frames.append(frame)


def sections_of(frame):
    data = frame[5:-1]
    return [tuple(data[i:i + 5]) for i in range(0, len(data), 5)]


class Driver(unittest.TestCase):
    def make(self, **kw):
        self.t = FakeTransport()
        self.now = 0.0
        self.sleeps = []
        return LedDriver(self.t, clock=lambda: self.now, sleep=self.sleeps.append, **kw)

    def test_one_section_per_led_and_11_per_packet(self):
        driver = self.make(packet_delay=0.004)
        colors = np.arange(75, dtype=np.uint8).reshape(25, 3)
        driver.send(colors)
        self.assertEqual([len(sections_of(f)) for f in self.t.frames], [11, 11, 3])
        first = sections_of(self.t.frames[0])[0]
        self.assertEqual(first, (1, 0, 1, 2, 1))
        last = sections_of(self.t.frames[-1])[-1]
        self.assertEqual(last, (25, 72, 73, 74, 25))
        for f in self.t.frames:
            self.assertEqual(f[-1], sum(f[:-1]) % 256)
        self.assertEqual([f[3] for f in self.t.frames], [1, 2, 3])

    def test_pause_between_packets_only(self):
        driver = self.make(packet_delay=0.004)
        driver.send(np.zeros((25, 3), np.uint8))
        self.assertEqual(self.sleeps, [0.004, 0.004])

    def test_only_changed_leds_are_sent(self):
        driver = self.make(only_changes=True, keepalive=1.0)
        colors = np.zeros((30, 3), np.uint8)
        driver.send(colors)
        self.t.frames.clear()
        self.assertEqual(driver.send(colors), 0)
        self.assertEqual(self.t.frames, [])
        colors[4] = (9, 8, 7)
        self.assertEqual(driver.send(colors), 1)
        self.assertEqual(sections_of(self.t.frames[0]), [(5, 9, 8, 7, 5)])

    def test_keepalive_resends_everything(self):
        driver = self.make(only_changes=True, keepalive=1.0)
        colors = np.zeros((12, 3), np.uint8)
        driver.send(colors)
        self.now = 1.5
        self.assertEqual(driver.send(colors), 12)

    def test_off_resets_state(self):
        driver = self.make()
        colors = np.ones((5, 3), np.uint8)
        driver.send(colors)
        driver.off()
        self.assertEqual(driver.send(colors), 5)


if __name__ == "__main__":
    unittest.main()
