"""48-bit handoff is diagnostic only; no physical control bits are invented."""
import hashlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "harness"))
import dubna as D  # noqa: E402
from guest_handoff_probe import trace  # noqa: E402


def sample():
    memory = bytearray(32768 * 6)
    def put(address, word):
        memory[address * 6:address * 6 + 6] = word.to_bytes(6, "big")
    put(0o2000, D.encode_word(0, D.encode_half("*57", 0, 13)))
    put(0o557, 0xDC0000090000)  # UJ (15), UTC
    put(0o50, D.encode_word(D.encode_half("atx", 0o3700), D.encode_half("aux", 0)))
    put(0o51, D.encode_word(D.encode_half("*70", 0o45), 0))
    state = {"k": 0o2000, "half": 1, "a": 123, "y": 0, "r": 6,
             "c": 0, "applyC": False, "m": [0] * 16}
    state["m"][13] = 0o50
    return bytes(memory), state


class GuestHandoffProbeTests(unittest.TestCase):
    def test_executes_guest_words_only_until_nested_io(self):
        memory, state = sample()
        result = trace(memory, state, hashlib.sha256(memory).hexdigest())
        self.assertEqual([row["name"] for row in result["trace"]],
                         ["*57", "uj", "atx", "aux"])
        self.assertEqual(result["stop_reason"], "before_nested_*70")
        self.assertEqual(result["hosted_service_calls"], 0)
        self.assertEqual(result["physical_control_bits"], "absent")
        self.assertFalse(result["find_verified"])
        self.assertFalse(result["hardwareOsBootProven"])

    def test_bad_hash_and_invalid_state_fail_before_execution(self):
        memory, state = sample()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            trace(memory, state, "0" * 64)
        state["m"][0] = 1
        with self.assertRaisesRegex(ValueError, "M registers"):
            trace(memory, state, hashlib.sha256(memory).hexdigest())
        with self.assertRaisesRegex(ValueError, "32768"):
            trace(b"", state, hashlib.sha256(b"").hexdigest())


if __name__ == "__main__":
    unittest.main()
