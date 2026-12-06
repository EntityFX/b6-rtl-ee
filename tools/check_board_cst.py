#!/usr/bin/env python3
"""Fail-closed check for the merged Tang 138K VGA board CST.

Verifies that `tang138k_dock_vga_rgb666.cst` is exactly the union of the 18
standard Dock pins and the 22 RGB666/sync/clock pins, that every ball and port
is unique, and that every bit of `besm6_tang138k_vga_board_top` is covered.

Usage:
    python tools/check_board_cst.py
    python tools/check_board_cst.py --cst fpga/tang138k/tang138k_dock_vga_rgb666.cst
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CST = ROOT / "fpga" / "tang138k" / "tang138k_dock_vga_rgb666.cst"
DEFAULT_WRAPPER = ROOT / "fpga" / "tang138k" / "besm6_tang138k_vga_board_top.sv"
STANDARD = ROOT / "fpga" / "tang138k" / "tang138k_dock.cst"
RGB = ROOT / "fpga" / "tang138k" / "tang138k_dock_rgb666_lcd.cst"

LOC_RE = re.compile(r'IO_LOC\s+"([^"]+)"\s+([^;]+);')
PORT_RE = re.compile(r'IO_PORT\s+"([^"]+)"\s+([^;]+);')
ANSI_RE = re.compile(
    r"(input|output)\s+logic\s+(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*(\w+)"
)


def _strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def parse_cst(path: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    text = _strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    locs = [(m.group(1), m.group(2).strip()) for m in LOC_RE.finditer(text)]
    ports = [(m.group(1), m.group(2).strip()) for m in PORT_RE.finditer(text)]
    return locs, ports


def wrapper_bits(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    header = text.split(") (", 1)[1].split(");", 1)[0]
    bits: list[str] = []
    for m in ANSI_RE.finditer(header):
        _dir, _rng, msb_s, lsb_s, name = m.groups()
        if msb_s is None:
            bits.append(name)
            continue
        msb, lsb = int(msb_s), int(lsb_s)
        lo, hi = (lsb, msb) if lsb <= msb else (msb, lsb)
        bits.extend(f"{name}[{i}]" for i in range(lo, hi + 1))
    return bits


def check_part(label: str, locs, ports, want: int) -> list[str]:
    errors: list[str] = []
    if len(locs) != want:
        errors.append(f"{label}: expected {want} IO_LOC, got {len(locs)}")
    if len(ports) != want:
        errors.append(f"{label}: expected {want} IO_PORT, got {len(ports)}")
    loc_names = [n for n, _ in locs]
    port_names = [n for n, _ in ports]
    balls = [b.strip() for _, b in locs]
    if len(set(loc_names)) != len(loc_names):
        errors.append(f"{label}: duplicate port name in IO_LOC")
    if len(set(port_names)) != len(port_names):
        errors.append(f"{label}: duplicate port name in IO_PORT")
    lower_balls = [b.lower() for b in balls]
    if len(set(lower_balls)) != len(lower_balls):
        dup = sorted({b for b in lower_balls if lower_balls.count(b) > 1})
        errors.append(f"{label}: duplicate ball(s): {', '.join(dup)}")
    if set(loc_names) != set(port_names):
        only_loc = sorted(set(loc_names) - set(port_names))
        only_port = sorted(set(port_names) - set(loc_names))
        errors.append(
            f"{label}: IO_LOC/IO_PORT mismatch "
            f"(loc-only={only_loc}, port-only={only_port})"
        )
    for name, ball in locs:
        if not re.fullmatch(r"[A-Z]{1,2}\d{1,2}", ball.strip()):
            errors.append(f"{label}: unexpected ball {ball!r} for {name}")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cst", type=Path, default=DEFAULT_CST)
    ap.add_argument("--wrapper", type=Path, default=DEFAULT_WRAPPER)
    ap.add_argument("--standard", type=Path, default=STANDARD)
    ap.add_argument("--rgb", type=Path, default=RGB)
    args = ap.parse_args(argv)

    errors: list[str] = []
    for path in (args.cst, args.wrapper, args.standard, args.rgb):
        if not path.is_file():
            print(f"ERROR: missing {path}", file=sys.stderr)
            return 1

    merged_locs, merged_ports = parse_cst(args.cst)
    std_locs, std_ports = parse_cst(args.standard)
    rgb_locs, rgb_ports = parse_cst(args.rgb)

    errors += check_part("standard", std_locs, std_ports, 18)
    errors += check_part("rgb666", rgb_locs, rgb_ports, 22)
    errors += check_part("merged", merged_locs, merged_ports, 40)

    # The merged CST must be the exact union of the two source fragments.
    std_names = {n for n, _ in std_locs}
    rgb_names = {n for n, _ in rgb_locs}
    merged_names = {n for n, _ in merged_locs}
    if merged_names != std_names | rgb_names:
        errors.append("merged ports are not the union of the two source CSTs")
    overlap = std_names & rgb_names
    if overlap:
        errors.append(f"source CSTs overlap: {sorted(overlap)}")
    std_balls = {b.strip().lower() for _, b in std_locs}
    rgb_balls = {b.strip().lower() for _, b in rgb_locs}
    if std_balls & rgb_balls:
        errors.append(f"source balls overlap: {sorted(std_balls & rgb_balls)}")

    # Every wrapper bit must be present exactly once, and nothing else.
    exposed = wrapper_bits(args.wrapper)
    if len(exposed) != 40:
        errors.append(f"wrapper exposes {len(exposed)} bits, expected 40")
    missing = sorted(set(exposed) - merged_names)
    extra = sorted(merged_names - set(exposed))
    if missing:
        errors.append(f"exposed wrapper bits not constrained: {missing}")
    if extra:
        errors.append(f"CST constrains non-exposed ports: {extra}")
    if len(exposed) != len(set(exposed)):
        errors.append("wrapper bit names are repeated")

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        print("CST CHECK: FAIL", file=sys.stderr)
        return 1

    print(
        f"CST CHECK: PASS ({len(merged_locs)} pins = 18 standard + 22 RGB666; "
        f"{len(set(b for _, b in merged_locs))} distinct balls; "
        f"{len(set(exposed))} wrapper bits covered)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
