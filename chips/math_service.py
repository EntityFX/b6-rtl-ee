"""Hosted *50 service, ported from C# HostedMathService.

This is a host service, not a hardware extracode implementation.  It owns the
persistent E50 text parser/formatter position exactly like the C# partial class:
`HostedMathService.Operations.cs` for the subcommand table and
`HostedMathService.E50.cs` for parse/format.  Clock policy follows
`HostedClockService*.cs`: fixed DATE unless wall clock is explicitly enabled and
CTIME/STIME use an explicitly supplied guest-time callback, otherwise zero.
"""
from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from harness import besm6_to_double, double_to_besm6  # noqa: E402

MASK48 = (1 << 48) - 1
MASK15 = (1 << 15) - 1


class E50Error(RuntimeError):
    """Explicit refusal for an unimplemented *50 subcommand."""


class PlotterState:
    """Minimal state needed by E50 066 (C# Plotter.ChangePage)."""

    def __init__(self):
        self.page_number = 0

    def change_page(self):
        self.page_number += 1


class BytePointer:
    """Byte-in-word pointer from Besm6.Processor.Memory.BytePointer.cs."""

    def __init__(self, service, word_addr, byte_index=0):
        self.service = service
        self.word_addr = word_addr & MASK15
        self.byte_index = byte_index

    def peek(self):
        word = self.service._read_word(self.word_addr)
        return (word >> (40 - self.byte_index * 8)) & 0xFF

    def get(self):
        value = self.peek()
        self.increment()
        return value

    def put(self, value):
        shift = 40 - self.byte_index * 8
        mask = 0xFF << shift
        word = (self.service._read_word(self.word_addr) & ~mask) | ((value & 0xFF) << shift)
        self.service._write_word(self.word_addr, word & MASK48)
        self.increment()

    def increment(self):
        self.byte_index += 1
        if self.byte_index == 6:
            self.byte_index = 0
            self.word_addr = (self.word_addr + 1) & MASK15


def _is_digit(byte):
    return 0x30 <= byte <= 0x39


def _is_char(byte):
    # C# HostedMathService.E50.cs: A-Z or `..~.
    return 65 <= byte <= 90 or 96 <= byte <= 126


def _dotnet_scientific(value, precision):
    """Match ToString("E<precision>", InvariantCulture).ToUpperInvariant().

    .NET emits at least three exponent digits; Python emits at least two.
    """
    text = f"{value:.{precision}E}"
    mantissa, exponent = text.split("E")
    sign = exponent[0]
    digits = exponent[1:].lstrip("0") or "0"
    return f"{mantissa}E{sign}{digits.rjust(3, '0')}"


def _good_for_fixed_format(value, precision):
    value = abs(value)
    if value == 0 or value >= 1:
        return True
    return value * math.pow(10, precision) >= 1


class HostedMathService:
    """One owner of E50 numeric, text, DATE and CTIME/STIME semantics."""

    NOOP_SUBCOMMANDS = frozenset({
        52, 57, 61, 62, 66, 67, 130, 131, 133, 136, 139,
        28815, 28819, 28830, 29331, 29824, 29833, 29836,
        29838, 29840, 29841, 29842, 30848, 31161, 31163, 31872,
    })

    def __init__(self, cpu, plotter=None, use_wall_clock=False, guest_time_seconds=None):
        self.cpu = cpu
        self.plotter = plotter or PlotterState()
        self.use_wall_clock = use_wall_clock is True
        self.guest_time_seconds = guest_time_seconds
        self._e50_parse_index = 0
        self._e50_parse_last_word_addr = 0
        self._e50_parse_last_byte_index = 0
        self._e50_format_destination = 0

    # ── low-level CPU/memory surface ────────────────────────────────────────

    def _get_a(self):
        return self.cpu.a & MASK48

    def _set_a(self, value):
        self.cpu.a = value & MASK48

    def _set_y(self, value):
        self.cpu.set_y(value & MASK48)

    def _get_m(self, index):
        return self.cpu.get_m(index)

    def _set_m(self, index, value):
        self.cpu.set_m(index, value & MASK15)

    def _read_word(self, address):
        return self.cpu.ram.read_word(address & MASK15) & MASK48

    def _write_word(self, address, value):
        self.cpu.ram.write_word(address & MASK15, value & MASK48)

    # ── clock policy ────────────────────────────────────────────────────────

    def date_word(self):
        if self.use_wall_clock:
            now = datetime.now()
            day, month = now.day, now.month
            year = now.year % 100
            hour, minute, second = now.hour, now.minute, now.second
        else:
            # HostedClockService.Date.cs fixed date: 04.07.2024 23:45:56.
            day, month, year = 4, 7, 24
            hour, minute, second = 23, 45, 56
        return (
            ((day // 10) & 0x3) << 46 | (day % 10) << 42
            | ((month // 10) & 0xF) << 38 | (month % 10) << 34
            | ((year // 10) & 0xF) << 30 | (year % 10) << 26
            | ((hour // 10) & 0x3) << 24 | (hour % 10) << 20
            | ((minute // 10) & 0xF) << 16 | (minute % 10) << 12
            | ((second // 10) & 0xF) << 8 | (second % 10) << 4
        ) & MASK48

    def _guest_time_seconds(self):
        # C#: GuestTimeSeconds?.Invoke() ?? 0.  No host clock is substituted.
        if self.guest_time_seconds is None:
            return 0.0
        return float(self.guest_time_seconds())

    # ── numeric functions ───────────────────────────────────────────────────

    def floor(self):
        self._set_a(double_to_besm6(math.floor(besm6_to_double(self._get_a()))))

    def _elementary(self, fn):
        value = besm6_to_double(self._get_a())
        try:
            if fn == 0:      # sqrt: negative input is clamped to zero
                result = math.sqrt(max(value, 0.0))
            elif fn == 1:
                result = math.sin(value)
            elif fn == 2:
                result = math.cos(value)
            elif fn == 3:
                result = math.atan(value)
            elif fn == 4:    # asin: C# clamps to [-1, 1]
                result = math.asin(max(-1.0, min(1.0, value)))
            elif fn == 5:    # ln: non-positive input returns zero
                if value <= 0:
                    self._set_a(0)
                    return
                result = math.log(value)
            elif fn == 6:
                result = math.exp(value)
            elif fn == 7:
                result = math.floor(value)
            else:
                raise E50Error(f"Unimplemented *50 {fn:o}")
        except (ValueError, OverflowError):
            # Word48.FromDouble maps NaN/Inf to zero; overflow of exp is such a case.
            result = math.inf
        self._set_a(double_to_besm6(result))

    # ── E50 014/017: text parser and formatter ─────────────────────────────

    def parse(self):
        input_word = self._get_a()
        src_addr = input_word & 0x7FFF
        star_slash_flag = bool((input_word >> 16) & 1)
        char_mode = bool((input_word >> 18) & 1)
        src_reg = (input_word >> 20) & 0xF

        word_addr = self._e50_parse_last_word_addr
        byte_idx = self._e50_parse_last_byte_index
        index = self._e50_parse_index
        if src_reg != 0:
            src_addr = (src_addr + self._get_m(src_reg)) & MASK15
        if src_addr != 0:
            word_addr, byte_idx, index = src_addr, 0, 0
        elif word_addr == 0:
            self._set_m(14, 0)
            self._set_a(0)
            return

        def save(bp, count):
            self._e50_parse_last_word_addr = bp.word_addr
            self._e50_parse_last_byte_index = bp.byte_index
            self._e50_parse_index = count

        def single(kind, byte, count):
            self._set_m(14, kind)
            self._set_y((count << 24) | byte)
            self._set_a((byte << 40) | (0x20 << 32) | (0x20 << 24)
                        | (0x20 << 16) | (0x20 << 8) | 0x20)

        if char_mode:
            bp = BytePointer(self, word_addr, byte_idx)
            while True:
                if bp.word_addr == 0:
                    self._set_m(14, 0)
                    self._set_y(index << 24)
                    self._set_a(0)
                    return
                byte = bp.get()
                index += 1
                if byte == 0 or byte == 0x0A:
                    single(0, byte, index)
                elif _is_digit(byte):
                    single(1, byte, index)
                elif byte in (0x2A, 0x2F) and star_slash_flag:
                    single(2, byte, index)
                elif _is_char(byte):
                    single(2, byte, index)
                else:
                    single(3, byte, index)
                save(bp, index)
                return

        bp = BytePointer(self, word_addr, byte_idx)
        while True:
            if bp.word_addr == 0:
                self._set_m(14, 0)
                self._set_a(0)
                return
            byte = bp.get()
            index += 1
            if byte == 0 or byte == 0x0A:
                self._set_m(14, 6)
                save(bp, index)
                self._set_a(byte)
                return
            if byte == 0x20:
                continue
            if _is_digit(byte):
                value = byte - 0x30
                while True:
                    byte = bp.get()
                    index += 1
                    if not _is_digit(byte):
                        break
                    value = (value << 3) + (byte - 0x30)
                self._set_m(14, 1)
                self._set_y((index << 24) | byte)
                save(bp, index)
                self._set_a(value)
                return
            if byte == 0x2D:  # '-'
                peek = bp.peek()
                if _is_digit(peek):
                    byte = bp.get()
                    index += 1
                    value = byte - 0x30
                    while True:
                        byte = bp.get()
                        index += 1
                        if not _is_digit(byte):
                            break
                        value = (value << 3) + (byte - 0x30)
                    self._set_m(14, 1)
                    self._set_y((index << 24) | byte)
                    save(bp, index)
                    self._set_a(-value)
                    return
                self._set_m(14, 6)
                save(bp, index)
                self._set_a(0x2D)
                return
            if byte in (0x2A, 0x2F):
                if star_slash_flag:
                    self._parse_ident(bp, index, star_slash_flag, byte)
                    return
                self._set_m(14, 6)
                save(bp, index)
                self._set_a(byte)
                return
            if not _is_char(byte):
                self._set_m(14, 6)
                save(bp, index)
                self._set_a(byte)
                return
            self._parse_ident(bp, index, star_slash_flag, byte)
            return

    def _parse_ident(self, bp, index, star_slash_flag, first_byte):
        ident = [first_byte]
        while len(ident) < 16:
            byte = bp.get()
            index += 1
            if (not _is_char(byte) and not _is_digit(byte)
                    and not (star_slash_flag and byte in (0x2A, 0x2F))):
                break
            ident.append(byte)
        ident.extend([0x20] * (16 - len(ident)))

        self._set_m(14, 4)
        y = 0
        for i in range(6, 12):
            y |= ident[i] << ((11 - i) * 8)
        self._set_y(y)
        self._e50_parse_last_word_addr = bp.word_addr
        self._e50_parse_last_byte_index = bp.byte_index
        self._e50_parse_index = index
        a = 0
        for i in range(6):
            a |= ident[i] << ((5 - i) * 8)
        self._set_a(a)

    def format(self):
        input_word = self._get_a()
        dest_addr = input_word & 0x7FFF
        precision = (input_word >> 15) & 0xF
        right_align = bool((input_word >> 19) & 1)
        dest_reg = (input_word >> 20) & 0xF
        src_addr = (input_word >> 24) & 0x7FFF
        width = (input_word >> 39) & 0x1F
        src_reg = (input_word >> 44) & 0xF

        actual_src = (src_addr + self._get_m(src_reg)) & MASK15 if src_reg else src_addr
        value = besm6_to_double(self._read_word(actual_src))
        if dest_addr != 0 or dest_reg != 0:
            self._e50_format_destination = (dest_addr + self._get_m(dest_reg)) & MASK15
        if width == 0:
            self._set_m(14, 0)
            self._set_a(0)
            return

        scientific = _dotnet_scientific(value, precision)
        if _good_for_fixed_format(value, precision):
            fixed = f"{value:.{precision}f}"
            result = fixed if len(fixed) <= len(scientific) else scientific
        else:
            result = scientific

        overflow = len(result) > width
        if not right_align:
            if len(result) < width:
                result = result.ljust(width)
            elif overflow:
                result = result[:width]
        elif overflow:
            result = result[-width:]
        elif len(result) < width:
            result = result.rjust(width)

        bp = BytePointer(self, self._e50_format_destination, 0)
        for char in result:
            bp.put(ord(char))
        while bp.byte_index != 0:
            bp.put(0x20)
        self._set_m(14, 1 if overflow else 0)
        self._set_a(width)

    # ── subcommand dispatch ─────────────────────────────────────────────────

    def execute(self, fn=None):
        if fn is None:
            fn = self._get_m(14) & 0x7FFF
        if fn <= 7:
            self._elementary(fn)
        elif fn == 12:
            self.parse()
        elif fn == 15:
            self.format()
        elif fn == 54:
            self.plotter.change_page()
            self._set_a(0)
        elif fn == 55:
            self._set_a(self.date_word())
        elif fn == 137:
            raise E50Error("Task paused waiting for tape")
        elif fn == 28735 or fn == 28808:  # 070077 CTIME, 070210 CPU seconds
            self._set_a(double_to_besm6(self._guest_time_seconds()))
        elif fn == 28800:
            self._set_a(0x8000)
        elif fn == 28812:
            self._set_a(int("1234567012345670", 8))
        elif fn in self.NOOP_SUBCOMMANDS:
            return
        else:
            raise E50Error(f"Unimplemented extracode *50 {fn:o}")
