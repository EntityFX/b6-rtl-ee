"""Hosted *50 port: numeric, parse/format, DATE and CTIME/STIME policies.

All expectations here come from ../besm6.net HostedMathService*.cs and
HostedClockService*.cs.  This is a hosted diagnostic service, not a hardware
extracode or a guest OS handler.
"""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
import dubna as D  # noqa: E402
from block_io import BlockIo  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from math_service import (  # noqa: E402
    E50Error, HostedMathService, _dotnet_scientific,
)


def pack_ascii(data: bytes) -> int:
    """Pack six bytes into a 48-bit word, MSB first (BytePointer layout)."""
    padded = data[:6].ljust(6, b" ")
    word = 0
    for index, byte in enumerate(padded):
        word |= byte << (40 - index * 8)
    return word


def unpack_ascii(word: int) -> bytes:
    return bytes((word >> (40 - index * 8)) & 0xFF for index in range(6))


class HostedMathServiceTests(unittest.TestCase):
    def machine(self, guest_time_seconds=None):
        machine = BlockMachine()
        io = BlockIo(machine, guest_time_seconds=guest_time_seconds)
        machine.extracode = io
        return machine, io

    def run50(self, machine, fn, a=0):
        machine.a.clock(a & ((1 << 48) - 1))
        machine.step(D.encode_half("*50", fn))

    def test_numeric_functions_follow_besm6_math(self):
        machine, _ = self.machine()
        word = D.double_to_besm6
        self.run50(machine, 0, word(-4.0))       # sqrt clamps negative to zero
        self.assertEqual(machine.a.value, 0)
        self.run50(machine, 4, word(2.0))        # asin clamps to [-1, 1]
        self.assertEqual(machine.a.value, word(math.asin(1.0)))
        self.run50(machine, 5, word(0.0))        # ln(x <= 0) returns zero
        self.assertEqual(machine.a.value, 0)
        self.run50(machine, 6, word(1e300))      # overflow maps to zero
        self.assertEqual(machine.a.value, 0)
        self.run50(machine, 7, word(-1.5))
        self.assertEqual(machine.a.value, word(math.floor(-1.5)))

    def test_documented_noops_keep_a(self):
        machine, _ = self.machine()
        for fn in HostedMathService.NOOP_SUBCOMMANDS:
            self.run50(machine, fn, 0o123456)
            self.assertEqual(machine.a.value, 0o123456, f"*50 {fn:o}")

    def test_plotter_page_change(self):
        machine, io = self.machine()
        before = io.math.plotter.page_number
        self.run50(machine, 54, 0o777)
        self.assertEqual(io.math.plotter.page_number, before + 1)
        self.assertEqual(machine.a.value, 0)

    def test_fixed_date_word_matches_csharp(self):
        machine, _ = self.machine()
        self.run50(machine, 55)
        # 04.07.2024 23:45:56, decisec 0 (HostedClockService.Date.cs).
        self.assertEqual(machine.a.value, 0o401622215052540)

    def test_ctime_and_stime_use_explicit_guest_clock_or_zero(self):
        machine, _ = self.machine(guest_time_seconds=lambda: 12.34)
        expected = D.double_to_besm6(12.34)
        for fn in (28735, 28808):
            self.run50(machine, fn)
            self.assertEqual(machine.a.value, expected, f"*50 {fn:o}")

        machine, io = self.machine()
        self.run50(machine, 28808)
        self.assertEqual(machine.a.value, 0)
        self.assertIsNone(io.math.guest_time_seconds)

    def test_fixed_service_replies(self):
        machine, _ = self.machine()
        self.run50(machine, 28800)
        self.assertEqual(machine.a.value, 0x8000)
        self.run50(machine, 28812)
        self.assertEqual(machine.a.value, int("1234567012345670", 8))

    def test_unknown_and_pause_are_explicit(self):
        machine, _ = self.machine()
        with self.assertRaisesRegex(E50Error, "Task paused waiting for tape"):
            self.run50(machine, 137)
        machine, _ = self.machine()
        with self.assertRaisesRegex(E50Error, r"Unimplemented extracode \*50 777"):
            self.run50(machine, 0o777)

    def test_dotnet_exponent_has_three_digits(self):
        self.assertEqual(_dotnet_scientific(0.00123, 2), "1.23E-003")
        self.assertEqual(_dotnet_scientific(12.5, 0), "1E+001")
        self.assertEqual(_dotnet_scientific(0.0, 2), "0.00E+000")

    def test_parse_number_then_delimiter_continues_state(self):
        machine, _ = self.machine()
        machine.memory.write_math(0o2000, pack_ascii(b"12 \nAB"))
        machine.memory.write_math(0o2001, 0)

        self.run50(machine, 12, 0o2000)
        self.assertEqual(machine.address.get_m(14), 1)
        self.assertEqual(machine.a.value, 0o12)
        self.assertEqual(machine.y.value, (3 << 24) | 0x20)

        self.run50(machine, 12, 0)
        self.assertEqual(machine.address.get_m(14), 6)
        self.assertEqual(machine.a.value, 0x0A)

    def test_parse_identifier_uses_six_byte_word(self):
        machine, _ = self.machine()
        machine.memory.write_math(0o2000, pack_ascii(b"AB "))
        machine.memory.write_math(0o2001, 0)
        self.run50(machine, 12, 0o2000)
        self.assertEqual(machine.address.get_m(14), 4)
        self.assertEqual(machine.a.value, pack_ascii(b"AB    "))
        self.assertEqual(machine.y.value, pack_ascii(b"      "))

    def test_char_mode_returns_one_byte(self):
        machine, _ = self.machine()
        machine.memory.write_math(0o2000, pack_ascii(b"7ABC"))
        self.run50(machine, 12, 0o2000 | (1 << 18))
        self.assertEqual(machine.address.get_m(14), 1)
        self.assertEqual(machine.a.value, pack_ascii(b"7     "))
        self.assertEqual(machine.y.value, (1 << 24) | ord("7"))

    def test_format_fixed_and_scientific(self):
        machine, io = self.machine()
        machine.memory.write_math(0o3000, D.double_to_besm6(12.5))
        control = 0o2000 | (2 << 15) | (0o3000 << 24) | (10 << 39)
        self.run50(machine, 15, control)
        self.assertEqual(machine.address.get_m(14), 0)
        self.assertEqual(machine.a.value, 10)
        self.assertEqual(unpack_ascii(machine.memory.read_math(0o2000)), b"12.50 ")
        self.assertEqual(unpack_ascii(machine.memory.read_math(0o2001)), b"      ")

        machine.memory.write_math(0o3000, D.double_to_besm6(0.00123))
        control = 0o2000 | (2 << 15) | (0o3000 << 24) | (12 << 39)
        self.run50(machine, 15, control)
        self.assertEqual(unpack_ascii(machine.memory.read_math(0o2000)), b"1.23E-")
        self.assertEqual(unpack_ascii(machine.memory.read_math(0o2001)), b"003   ")

    def test_format_overflow_right_align_and_zero_width(self):
        machine, io = self.machine()
        machine.memory.write_math(0o3000, D.double_to_besm6(12345.0))
        control = (0o2000 | (0 << 15) | (1 << 19) | (0o3000 << 24)
                   | (4 << 39))
        self.run50(machine, 15, control)
        self.assertEqual(machine.address.get_m(14), 1)
        self.assertEqual(machine.a.value, 4)
        self.assertEqual(unpack_ascii(machine.memory.read_math(0o2000)), b"2345  ")

        self.run50(machine, 15, 0o2000)
        self.assertEqual(machine.address.get_m(14), 0)
        self.assertEqual(machine.a.value, 0)

    def test_e57_floor_uses_the_same_math_service(self):
        machine, io = self.machine()
        machine.a.clock(D.double_to_besm6(-1.5))
        machine.address.set_m(14, 0)
        io("*57", 0, machine)
        self.assertEqual(machine.a.value, D.double_to_besm6(math.floor(-1.5)))


if __name__ == "__main__":
    unittest.main()
