#!/usr/bin/env python3
"""Generate FPU-heavy sparse $readmemh images for the Verilator harness.

The images use the exact same encoding as ``sv/tb/besm6_core_pipe_lockstep_tb.sv``
(short/long BESM-6 halfwords, two halves per 48-bit word) and the same program
shape as the directed lockstep programs 41-43/49.  They boot at K=0x20/H=0,
which is what ``verilator/sim_main.cpp`` and ``verilator/ref_tb.sv`` use.

Run from the repository root:

    python -X utf8 verilator/gen_fpu_mem.py

Outputs (all under verilator/):
    prog_fpu_div.mem
    prog_fpu_pack.mem
    prog_fpu_count.mem
    prog_fpu_back2back.mem
    prog_fpu_dependent.mem
    prog_fpu_busy_mem.mem
"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

OP = {
    "ATX": 0, "STX": 1, "XTS": 3,
    "A_PLUS_X": 4, "A_MINUS_X": 5, "X_MINUS_A": 6, "AMX": 7,
    "XTA": 8, "AAX": 9, "AEX": 10, "ARX": 11, "AVX": 12, "AOX": 13,
    "A_DIV_X": 14, "A_MUL_X": 15, "APX": 16, "AUX": 17, "ACX": 18,
    "ANX": 19, "E_PLUS_X": 20, "E_MINUS_X": 21, "ASX": 22, "XTR": 23,
    "RTE": 24, "YTA": 25, "E_PLUS_N": 28, "E_MINUS_N": 29, "ASN": 30,
    "NTR": 31, "ATI": 32, "STI": 33, "ITA": 34, "ITS": 35, "MTJ": 36,
    "J_PLUS_M": 37, "S50": 40, "S64": 52, "UTC": 66, "WTC": 67,
    "VTM": 68, "UTM": 69, "UZA": 70, "U1A": 71, "UJ": 72, "VJM": 73,
    "IJ": 74, "STOP": 75, "VZM": 76, "V1M": 77, "S36": 78, "VLM": 79,
}


def enc(op: int, reg: int, addr: int) -> int:
    """Encode one 24-bit half, exactly like the lockstep TB's enc()."""
    if op < 64:
        return ((reg & 0xF) << 20) | ((op & 0x3F) << 12) | (addr & 0xFFF)
    lng = op - 64
    return (((reg & 0xF) << 20) | (1 << 19) |
            ((lng & 0xF) << 15) | (addr & 0x7FFF))


class Image:
    def __init__(self) -> None:
        self.words: dict[int, int] = {}

    def half(self, word_addr: int, left: bool, op: int, reg: int,
             addr: int) -> None:
        e = enc(op, reg, addr)
        old = self.words.get(word_addr, 0)
        if left:
            self.words[word_addr] = ((old & 0x0000000000FFFFFF) |
                                     ((e & 0xFFFFFF) << 24))
        else:
            self.words[word_addr] = ((old & 0xFFFFFFFFFF000000) | e)

    def data(self, addr: int, value: int) -> None:
        self.words[addr] = value & 0xFFFFFFFFFFFF

    def write(self, path: Path) -> None:
        addrs = sorted(self.words)
        lines: list[str] = []
        prev = None
        for a in addrs:
            if prev is None or a != prev + 1:
                lines.append(f"@{a:06X}")
            lines.append(f"{self.words[a]:012X}")
            prev = a
        path.write_text("\n".join(lines) + "\n", encoding="ascii")


def fpu_div() -> Image:
    im = Image()
    im.half(0x20, True,  OP["NTR"], 0, 0)
    im.half(0x20, False, OP["XTA"], 0, 0x200)
    im.half(0x21, True,  OP["A_DIV_X"], 0, 0x201)
    im.half(0x21, False, OP["A_DIV_X"], 0, 0x202)
    im.half(0x22, True,  OP["A_DIV_X"], 0, 0x203)
    im.half(0x22, False, OP["A_DIV_X"], 0, 0x204)
    im.half(0x23, True,  OP["A_DIV_X"], 0, 0x205)
    im.half(0x23, False, OP["UJ"], 0, 0x20)
    im.data(0x200, 0x0123456789AB)
    im.data(0x201, 0x3F0000000002)
    im.data(0x202, 0x3F0000000003)
    im.data(0x203, 0x7E8000000000)  # 2^39 exact-divisor shortcut
    im.data(0x204, 0x000000000000)  # divide by zero
    im.data(0x205, 0x000000000001)  # tiny divisor
    return im


def fpu_pack() -> Image:
    im = Image()
    im.half(0x20, True,  OP["NTR"], 0, 0)
    im.half(0x20, False, OP["XTA"], 0, 0x200)
    im.half(0x21, True,  OP["APX"], 0, 0x201)
    im.half(0x21, False, OP["AUX"], 0, 0x202)
    im.half(0x22, True,  OP["APX"], 0, 0x203)
    im.half(0x22, False, OP["AUX"], 0, 0x204)
    im.half(0x23, True,  OP["UJ"], 0, 0x20)
    im.data(0x200, 0x0123456789AB)
    im.data(0x201, 0xFFFFFFFFFFFF)  # mask all ones
    im.data(0x202, 0x0000000000FF)
    im.data(0x203, 0x000000000000)  # mask zero
    im.data(0x204, 0xFFFFFFFFFFFF)
    return im


def fpu_count() -> Image:
    im = Image()
    im.half(0x20, True,  OP["NTR"], 0, 0)
    im.half(0x20, False, OP["XTA"], 0, 0x200)
    im.half(0x21, True,  OP["ACX"], 0, 0x201)
    im.half(0x21, False, OP["ANX"], 0, 0x202)
    im.half(0x22, True,  OP["ACX"], 0, 0x203)
    im.half(0x22, False, OP["ANX"], 0, 0x204)
    im.half(0x23, True,  OP["XTA"], 0, 0x205)  # A = 0
    im.half(0x23, False, OP["ANX"], 0, 0x206)  # ANX of zero
    im.half(0x24, True,  OP["UJ"], 0, 0x20)
    im.data(0x200, 0xFFFFFFFFFFFF)
    im.data(0x201, 0x000000000001)
    im.data(0x202, 0x0000000000FF)
    im.data(0x203, 0x800000000001)
    im.data(0x204, 0x000000000F0F)
    im.data(0x205, 0x000000000000)
    im.data(0x206, 0x00000000FFFF)
    return im


def fpu_back2back() -> Image:
    im = Image()
    im.half(0x20, True,  OP["NTR"], 0, 0)
    im.half(0x20, False, OP["XTA"], 0, 0x200)
    im.half(0x21, True,  OP["A_DIV_X"], 0, 0x201)
    im.half(0x21, False, OP["APX"], 0, 0x202)
    im.half(0x22, True,  OP["AUX"], 0, 0x203)
    im.half(0x22, False, OP["ACX"], 0, 0x204)
    im.half(0x23, True,  OP["ANX"], 0, 0x205)
    im.half(0x23, False, OP["APX"], 0, 0x206)
    im.half(0x24, True,  OP["AUX"], 0, 0x207)
    im.half(0x24, False, OP["ACX"], 0, 0x208)
    im.half(0x25, True,  OP["ANX"], 0, 0x209)
    im.half(0x25, False, OP["A_DIV_X"], 0, 0x20A)
    im.half(0x26, True,  OP["UJ"], 0, 0x20)
    im.data(0x200, 0x3F0000000001)
    im.data(0x201, 0x3F0000000002)
    im.data(0x202, 0xFFFFFFFFFFFF)
    im.data(0x203, 0x0000000000FF)
    im.data(0x204, 0x00000000FFFF)
    im.data(0x205, 0x000000000F0F)
    im.data(0x206, 0x000000000000)
    im.data(0x207, 0xFFFFFFFFFFFF)
    im.data(0x208, 0x000000000001)
    im.data(0x209, 0x800000000001)
    im.data(0x20A, 0x000000000003)
    return im


def fpu_dependent() -> Image:
    im = Image()
    im.half(0x20, True,  OP["NTR"], 0, 0x0017)
    im.half(0x20, False, OP["XTA"], 0, 0x200)
    im.half(0x21, True,  OP["A_DIV_X"], 0, 0x201)
    im.half(0x21, False, OP["APX"], 0, 0x202)
    im.half(0x22, True,  OP["AUX"], 0, 0x203)
    im.half(0x22, False, OP["ACX"], 0, 0x204)
    im.half(0x23, True,  OP["ANX"], 0, 0x205)
    im.half(0x23, False, OP["A_MUL_X"], 0, 0x206)
    im.half(0x24, True,  OP["ATX"], 0, 0x300)
    im.half(0x24, False, OP["XTA"], 0, 0x300)
    im.half(0x25, True,  OP["UJ"], 0, 0x20)
    im.half(0x25, False, OP["UJ"], 0, 0x25)
    im.data(0x200, 0x0123456789AB)
    im.data(0x201, 0x3F0000000002)
    im.data(0x202, 0xFFFFFFFFFFFF)
    im.data(0x203, 0xFFFFFFFFFFFF)
    im.data(0x204, 0x0000000000FF)
    im.data(0x205, 0xFFFFFFFFFFFF)
    im.data(0x206, 0x3F0000000001)
    return im


def fpu_busy_mem() -> Image:
    im = Image()
    im.half(0x20, True,  OP["VTM"], 15, 0x0A00)
    im.half(0x20, False, OP["NTR"], 0, 0)
    im.half(0x21, True,  OP["XTA"], 0, 0x200)
    im.half(0x21, False, OP["A_DIV_X"], 0, 0x201)
    im.half(0x22, True,  OP["ATX"], 0, 0x300)
    im.half(0x22, False, OP["XTA"], 0, 0x300)
    im.half(0x23, True,  OP["STX"], 0, 0x301)
    im.half(0x23, False, OP["XTS"], 0, 0x302)
    im.half(0x24, True,  OP["ITS"], 0, 0x0001)
    im.half(0x24, False, OP["STI"], 0, 0x0002)
    im.half(0x25, True,  OP["A_DIV_X"], 0, 0x202)
    im.half(0x25, False, OP["ATX"], 0, 0x303)
    im.half(0x26, True,  OP["UJ"], 0, 0x20)
    im.data(0x200, 0x0123456789AB)
    im.data(0x201, 0x3F0000000002)
    im.data(0x202, 0x3F0000000003)
    return im


def main() -> None:
    programs = {
        "prog_fpu_div.mem": fpu_div(),
        "prog_fpu_pack.mem": fpu_pack(),
        "prog_fpu_count.mem": fpu_count(),
        "prog_fpu_back2back.mem": fpu_back2back(),
        "prog_fpu_dependent.mem": fpu_dependent(),
        "prog_fpu_busy_mem.mem": fpu_busy_mem(),
    }
    for name, image in programs.items():
        path = HERE / name
        image.write(path)
        print(f"wrote {path} ({len(image.words)} words)")


if __name__ == "__main__":
    main()
