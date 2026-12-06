#!/usr/bin/env python3
"""Generate the shared Verilator/Icarus video-capture scene ROM.

The Verilator C++ harness and the Icarus control testbench instantiate the
same ``video_scene`` module.  This script emits ``video_scene_rom.svh`` with
one command ROM per directed scene, so both simulators are driven by exactly
the same cycle-level stimulus.  Nothing here renders pixels: the ROM only
contains real UI input events (print bytes, UART key bytes, menu state and
frame waits).

Run from the repository root:

    python -X utf8 verilator/video/gen_scene.py

The generated file is committed; the build does not depend on Python.
"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "video_scene_rom.svh"

# Command opcodes understood by verilator/video/video_scene.sv.
OP_END = 0
OP_WAIT_SOC = 1
OP_WAIT_FRAMES = 2
OP_UART = 3
OP_PRINT = 4
OP_MENU_ACTIVE = 5

# Scene ids.  Keep in sync with video_scene.sv / sim_video_main.cpp.
SCENES = [
    "acpu_early",
    "menu",
    "debug_mem",
    "scroll_new",
    "scroll_home",
    "term",
    "debug_regs",
]

# The scripted ACPU listing from sv/tb/tb_besm6_sim_capture.sv.  ACPU_LINES is
# 160 there; scenes using fewer lines must use the same base so the first rows
# match the reference capture.
ACPU_LINES = 160


def acpu_line(n: int) -> str:
    if n == 0:
        return "*ASSEM"
    if n == 1:
        return "PROGRAM: ,NAME,"
    if n == 2:
        return "         ,*64 , INF64"
    if n == 3:
        return "         ,*74 ,"
    if n == 4:
        return "INF64:   ,    , TEXT"
    if n == 5:
        return "         ,    , TEXT"
    if n == 6:
        return "         ,001 ,"
    if n == 7:
        return "        8,    ,"
    if n == 8:
        return "TEXT:    ,GOST, 18 PRIVET, MIR!"
    if n == 9:
        return "         ,GOST, 6 231"
    if n == 10:
        return "         ,END ,"
    if n == 11:
        return "*EXECUTE"
    if n == 12:
        return "PRIVET, MIR!"
    if n == 13:
        return "STOP"
    if n == ACPU_LINES - 4:
        return "TEXT:    ,GOST, 18 PRIVET, MIR!"
    if n == ACPU_LINES - 3:
        return "PRIVET, MIR!"
    if n == ACPU_LINES - 2:
        return "*EXECUTE"
    if n == ACPU_LINES - 1:
        return "STOP"
    return f"MONSYS ASSEM  {n:04d}  ,A+X,ARRAY"


# Inverse of besm6_video_text::gost_to_ascii for the printable subset used by
# the ACPU line.  Unknown characters map to GOST space (0x0F).
GOST = {
    "0": 0x00, "1": 0x01, "2": 0x02, "3": 0x03, "4": 0x04,
    "5": 0x05, "6": 0x06, "7": 0x07, "8": 0x08, "9": 0x09,
    " ": 0x0F, "+": 0x0A, "-": 0x0B, "/": 0x0C, ",": 0x0D,
    ".": 0x0E, "(": 0x12, ")": 0x13, "=": 0x15, ";": 0x16,
    "[": 0x17, "]": 0x18, "*": 0x19, "<": 0x1D, ">": 0x1E,
    ":": 0x1F, "!": 0x5B,
    "A": 0x20, "B": 0x21, "V": 0x22, "G": 0x23, "D": 0x24,
    "E": 0x25, "Z": 0x26, "I": 0x28, "J": 0x29, "K": 0x2A,
    "L": 0x2B, "M": 0x2C, "N": 0x2D, "O": 0x2E, "P": 0x2F,
    "R": 0x30, "S": 0x31, "T": 0x32, "U": 0x33, "F": 0x34,
    "X": 0x35, "C": 0x36, "W": 0x38, "Y": 0x3A, "Q": 0x46,
}


def gost_enc(ch: str) -> int:
    if len(ch) != 1:
        raise ValueError(f"not a single character: {ch!r}")
    return GOST.get(ch, 0x0F)


def word(op: int, arg: int = 0) -> int:
    if not 0 <= op < 16:
        raise ValueError(op)
    if not 0 <= arg <= 0x0FFFFFFF:
        raise ValueError(arg)
    return (op << 28) | arg


def emit_print_line(rom: list[int], line: str, eol: bool = True) -> None:
    for ch in line:
        rom.append(word(OP_PRINT, gost_enc(ch)))
    if eol:
        rom.append(word(OP_PRINT, 0xFE))  # ACPU end-of-line


def emit_uart_bytes(rom: list[int], data: bytes) -> None:
    for byte in data:
        rom.append(word(OP_UART, byte))


# ACPI keys use the same UART escape sequences as the Icarus capture bench.
KEY_F1 = b"\x1bOP"
KEY_F2 = b"\x1bOQ"
KEY_F3 = b"\x1bOR"
KEY_F4 = b"\x1bOS"
KEY_HOME = b"\x1b[H"
KEY_END = b"\x1b[F"
KEY_PGUP = b"\x1b[5~"
KEY_PGDN = b"\x1b[6~"
KEY_ENTER = b"\r"
KEY_ESC = b"\x1b"


def scene_acpu_early() -> list[int]:
    rom: list[int] = []
    for n in range(30):
        emit_print_line(rom, acpu_line(n), eol=(n != 29))
    rom.append(word(OP_WAIT_FRAMES, 2))
    rom.append(word(OP_END))
    return rom


def scene_menu() -> list[int]:
    rom: list[int] = [word(OP_MENU_ACTIVE, 1)]
    emit_uart_bytes(rom, KEY_F4)
    rom.append(word(OP_WAIT_FRAMES, 4))
    rom.append(word(OP_END))
    return rom


def scene_debug_mem() -> list[int]:
    rom: list[int] = []
    emit_uart_bytes(rom, KEY_F3)
    rom.append(word(OP_WAIT_SOC, 400))
    emit_uart_bytes(rom, b"M")
    rom.append(word(OP_WAIT_FRAMES, 6))
    rom.append(word(OP_END))
    return rom


def scene_scroll_new() -> list[int]:
    rom: list[int] = []
    for n in range(60):
        emit_print_line(rom, acpu_line(n), eol=True)
    rom.append(word(OP_WAIT_FRAMES, 2))
    rom.append(word(OP_END))
    return rom


def scene_scroll_home() -> list[int]:
    rom: list[int] = []
    for n in range(60):
        emit_print_line(rom, acpu_line(n), eol=True)
    rom.append(word(OP_WAIT_FRAMES, 2))
    emit_uart_bytes(rom, KEY_HOME)
    rom.append(word(OP_WAIT_FRAMES, 3))
    rom.append(word(OP_END))
    return rom


def scene_term() -> list[int]:
    rom: list[int] = []
    emit_uart_bytes(rom, KEY_F2)
    for line in (
        b"BESM-6 FPGA SIM TERMINAL\r",
        b"READY> ",
    ):
        emit_uart_bytes(rom, line)
    rom.append(word(OP_WAIT_FRAMES, 2))
    rom.append(word(OP_END))
    return rom


def scene_debug_regs() -> list[int]:
    rom: list[int] = []
    emit_uart_bytes(rom, KEY_F3)
    rom.append(word(OP_WAIT_FRAMES, 2))
    rom.append(word(OP_END))
    return rom


BUILDERS = {
    "acpu_early": scene_acpu_early,
    "menu": scene_menu,
    "debug_mem": scene_debug_mem,
    "scroll_new": scene_scroll_new,
    "scroll_home": scene_scroll_home,
    "term": scene_term,
    "debug_regs": scene_debug_regs,
}


# The simulated 194-entry MENU snapshot from tb_besm6_sim_capture.sv.  Each
# name is 11 bytes: an 8-character base padded with spaces plus a 3-character
# extension.  Packed 88-bit literals keep the shared scene free of string
# functions that Verilator and Icarus spell differently.
MENU_NAMES = [
    "ALGOL   DUB",
    "ASSEM   DUB",
    "BEMSH   DUB",
    "BFIBON  DUB",
    "BHELLO  DUB",
    "DHRY    DUB",
    "HELLO   DUB",
    "SMOKE   DUB",
]


def name_bits(name: str) -> int:
    if len(name) != 11:
        raise ValueError(name)
    value = 0
    for i, ch in enumerate(name):
        value |= ord(ch) << (8 * i)
    return value


def main() -> None:
    roms = {name: BUILDERS[name]() for name in SCENES}
    total = sum(len(r) for r in roms.values())
    offsets: dict[str, int] = {}
    cursor = 0
    for name in SCENES:
        offsets[name] = cursor
        cursor += len(roms[name])

    lines: list[str] = []
    lines.append("// Generated by verilator/video/gen_scene.py; do not edit.")
    lines.append("// Shared cycle-level stimulus for the Verilator and Icarus paths.")
    lines.append("")
    lines.append(f"localparam int VSCENE_TOTAL = {total};")
    lines.append("")
    for idx, name in enumerate(MENU_NAMES):
        lines.append(
            f"localparam logic [87:0] VSCENE_MENU_NAME{idx} = "
            f"88'h{name_bits(name):022x};"
        )
    lines.append("")
    lines.append(f"logic [31:0] vscene_rom [0:VSCENE_TOTAL-1];")
    lines.append("initial begin")
    cursor = 0
    for name in SCENES:
        rom = roms[name]
        lines.append(f"  // scene {SCENES.index(name)}: {name} ({len(rom)} words)")
        for w in rom:
            lines.append(f"  vscene_rom[{cursor}] = 32'h{w:08x};")
            cursor += 1
    lines.append("end")
    lines.append("")
    lines.append("function automatic int vscene_offset(input int s);")
    lines.append("  case (s)")
    for idx, name in enumerate(SCENES):
        lines.append(f"    {idx}: return {offsets[name]}; // {name}")
    lines.append(f"    default: return {offsets[SCENES[0]]};")
    lines.append("  endcase")
    lines.append("endfunction")
    lines.append("")
    lines.append("function automatic int vscene_len(input int s);")
    lines.append("  case (s)")
    for idx, name in enumerate(SCENES):
        lines.append(f"    {idx}: return {len(roms[name])}; // {name}")
    lines.append(f"    default: return {len(roms[SCENES[0]])};")
    lines.append("  endcase")
    lines.append("endfunction")
    lines.append("")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({total} words, {len(SCENES)} scenes)")
    for name in SCENES:
        print(f"  scene {SCENES.index(name)} {name}: {len(roms[name])} words")


if __name__ == "__main__":
    main()
