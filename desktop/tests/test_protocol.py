import queue
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol import (  # noqa: E402
    can_start,
    race_summary,
    decode_line,
    make_send_command,
    parse_filter_id,
    parse_id,
    parse_payload,
    ready_mask_to_bools,
)
from can_gui import DemoLink  # noqa: E402


class FakeRoot:
    def __init__(self):
        self.callbacks = []

    def after(self, delay, callback):
        self.callbacks.append((delay, callback))


class ProtocolTest(unittest.TestCase):
    def test_decode_valid_status(self):
        self.assertEqual(decode_line(b'{"type":"status","node":2}\n')["node"], 2)

    def test_decode_bad_bytes(self):
        self.assertIsNone(decode_line(b"\xff\xfe"))
        self.assertIsNone(decode_line("broken"))
        self.assertIsNone(decode_line("[1,2,3]"))
        self.assertIsNone(decode_line('{"data":5}'))

    def test_can_ids_are_hex(self):
        self.assertEqual(parse_id("100"), 0x100)
        self.assertEqual(parse_id("0x6ff"), 0x6FF)
        self.assertEqual(parse_id("000"), 0x000)
        for invalid in ("", "XYZ", "0x700", "0x7FF", "-1"):
            with self.assertRaises(ValueError):
                parse_id(invalid)

    def test_filter_allows_control_and_extended(self):
        self.assertEqual(parse_filter_id("700"), 0x700)
        self.assertEqual(parse_filter_id("0x1FFFFFFF"), 0x1FFFFFFF)
        with self.assertRaises(ValueError):
            parse_filter_id("20000000")

    def test_payload(self):
        self.assertEqual(parse_payload("01 ab,FF"), b"\x01\xab\xff")
        self.assertEqual(parse_payload(""), b"")
        for invalid in ("GG", "01 " * 9, "0x123", "-1"):
            with self.assertRaises(ValueError):
                parse_payload(invalid)

    def test_transmit_command(self):
        self.assertEqual(make_send_command(0x123, b"\x0A\xff"), "SEND 123 0A FF")

    def test_ready_and_guard(self):
        self.assertEqual(ready_mask_to_bools(0b01), [True, False])
        ids = [0x100, 0x200]
        self.assertTrue(can_start(3, ids, "normal", 1))
        self.assertFalse(can_start(2, ids, "normal", 1))
        self.assertFalse(can_start(3, ids, "listen", 1))
        self.assertFalse(can_start(3, ids, "normal", 2))
        self.assertFalse(can_start(3, [0x100, 0x100], "normal", 1))
        self.assertFalse(can_start(15, [0x100, 0x200, 0x300, 0x80], "normal", 1))

    def test_race_summary_uses_measured_losses(self):
        a = dict(node=1,id=0x100,queued=True,complete=True,clean=True,peer_rx=24,expected=24,arb_lost_delta=0,tx_failed_delta=0)
        b = dict(a,node=2,id=0x200,arb_lost_delta=12)
        self.assertIn("Arbitraż potwierdzony: ECU 1", race_summary({1:a,2:b}))
        self.assertIn("ECU 2", race_summary({1:dict(a,id=0x300,arb_lost_delta=12),2:dict(b,arb_lost_delta=0)}))
        self.assertIn("brak utraty", race_summary({1:a,2:dict(b,arb_lost_delta=0)}))
        self.assertIn("niepełna", race_summary({1:a,2:dict(b,peer_rx=23)}))
        self.assertIn("niepełna", race_summary({1:a,2:dict(b,clean=False)}))
        self.assertIn("Oczekiwanie", race_summary({1:a}))

    def test_demo_handshake_and_results(self):
        messages = queue.Queue()
        demo = DemoLink(FakeRoot(), messages)
        demo._seed_peers()  # peer READY; local not yet READY
        demo.send("HELLO")
        demo.send("READY ON")
        demo.send("START")
        demo._demo_results()
        decoded = []
        while not messages.empty():
            decoded.append(messages.get())
        statuses = [m for m in decoded if m["type"] == "status"]
        self.assertEqual(statuses[-1]["ready_mask"], 3)
        starts = [m for m in decoded if m["type"] == "race_start"]
        self.assertEqual(len(starts), 1)
        results = [m for m in decoded if m["type"] == "race_result"]
        self.assertEqual(len(results), 2)
        self.assertEqual(len([m for m in results if m["competitor"]]), 2)
        demo.close()


if __name__ == "__main__":
    unittest.main()
