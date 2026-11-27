import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
import besm6tape as bt  # noqa: E402
from decoder import BLOCK_SUPPORTED, all_opcodes, decode, decoded_table, kind_of  # noqa: E402


class DecoderTests(unittest.TestCase):
    def test_all_table_opcodes_decode(self):
        table = decoded_table()
        self.assertEqual(len(table), len(all_opcodes()))
        self.assertEqual(len(table), 80)
        self.assertTrue(all(name == ins.name for name, ins in table.items()))

    def test_short_fields_and_long_flag(self):
        # atx 01234(3): reg=3, opcode atx=0, addr=01234
        short = (3 << 20) | 0o1234
        ins = decode(short)
        self.assertEqual((ins.name, ins.addr, ins.reg, ins.is_long),
                         ("atx", 0o1234, 3, False))
        # vtm 01234(2) is a long opcode.
        long = (2 << 20) | (1 << 19) | (bt.LONG.index("vtm") << 15) | 0o1234
        ins = decode(long)
        self.assertEqual((ins.name, ins.addr, ins.reg, ins.is_long),
                         ("vtm", 0o1234, 2, True))

    def test_categories(self):
        expected = {
            "xta": "memory", "a+x": "arithmetic", "a*x": "arithmetic",
            "uj": "control", "ntr": "control", "vtm": "index",
            "*64": "extracode", "mod": "privileged",
        }
        for name, kind in expected.items():
            self.assertEqual(kind_of(name), kind, name)

    def test_block_support_is_explicit(self):
        self.assertIn("a+x", BLOCK_SUPPORTED)
        self.assertIn("*64", BLOCK_SUPPORTED)
        self.assertIn("a*x", BLOCK_SUPPORTED)
        self.assertIn("*50", BLOCK_SUPPORTED)
        self.assertIn("*70", BLOCK_SUPPORTED)
        table = decoded_table()
        self.assertTrue(table["a+x"].block_supported)
        self.assertTrue(table["a*x"].block_supported)
        self.assertTrue(table["*64"].external)

    def test_invalid_half_is_rejected(self):
        for value in (-1, 1 << 24, None):
            with self.assertRaises(ValueError):
                decode(value)


if __name__ == "__main__":
    unittest.main()
