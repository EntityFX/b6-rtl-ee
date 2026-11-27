import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from drum import Drum  # noqa: E402


class DrumTests(unittest.TestCase):
    def test_write_and_read_block(self):
        drum = Drum()
        drum.write_block(1024, list(range(1024)))
        self.assertEqual(drum.read_block(1024)[0], 0)
        self.assertEqual(drum.read_block(1024)[1023], 1023)
        self.assertEqual(drum.read(2047), 1023)

    def test_bounds_and_width(self):
        drum = Drum()
        with self.assertRaises(IndexError):
            drum.read(-1)
        with self.assertRaises(IndexError):
            drum.write(1 << 15, 0)
        with self.assertRaises(ValueError):
            drum.write(0, 1 << 48)
        with self.assertRaises(IndexError):
            drum.read_block(32767, 2)
