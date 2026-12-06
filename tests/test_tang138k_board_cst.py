"""Source checks for the merged Tang 138K VGA/RGB666 board CST and recipe.

Read-only: no Yosys/nextpnr/P&R run.  Verifies that the merged CST is exactly
the union of the 18 standard Dock pins and the 22 RGB666/sync pins, that all
40 exposed wrapper bits are covered exactly once with distinct balls, and that
the board recipe/harness/check path select that artifact.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TANG = ROOT / "fpga" / "tang138k"
CST = TANG / "tang138k_dock_vga_rgb666.cst"
STANDARD = TANG / "tang138k_dock.cst"
RGB = TANG / "tang138k_dock_rgb666_lcd.cst"
WRAPPER = TANG / "besm6_tang138k_vga_board_top.sv"
RECIPE = TANG / "besm6_tang138k_vga_board_8m33.ys"
HARNESS = TANG / "run_138k_full.ps1"
RUN_CHECKS = TANG / "run_checks.ps1"
CHECKER = ROOT / "tools" / "check_board_cst.py"

LOC_RE = re.compile(r'IO_LOC\s+"([^"]+)"\s+([^;]+);')
PORT_RE = re.compile(r'IO_PORT\s+"([^"]+)"\s+([^;]+);')
ANSI_RE = re.compile(
    r"(input|output)\s+logic\s+(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*(\w+)"
)


def _strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def _cst_pairs(path: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    text = _strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    locs = [(m.group(1), m.group(2).strip()) for m in LOC_RE.finditer(text)]
    ports = [(m.group(1), m.group(2).strip()) for m in PORT_RE.finditer(text)]
    return locs, ports


def _wrapper_bits(path: Path) -> list[str]:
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


def test_deliverables_exist() -> None:
    for path in (CST, STANDARD, RGB, WRAPPER, RECIPE, HARNESS, RUN_CHECKS,
                 CHECKER):
        assert path.is_file(), f"missing {path}"


def test_merged_cst_is_18_plus_22_and_covers_all_40_ports() -> None:
    locs, ports = _cst_pairs(CST)
    std_locs, std_ports = _cst_pairs(STANDARD)
    rgb_locs, rgb_ports = _cst_pairs(RGB)

    assert len(std_locs) == 18
    assert len(std_ports) == 18
    assert len(rgb_locs) == 22
    assert len(rgb_ports) == 22
    assert len(locs) == 40
    assert len(ports) == 40

    names = [n for n, _ in locs]
    port_names = [n for n, _ in ports]
    balls = [b.strip() for _, b in locs]
    assert len(set(names)) == len(names), "duplicate port name in IO_LOC"
    assert len(set(port_names)) == len(port_names), "duplicate port name in IO_PORT"
    assert len({b.lower() for b in balls}) == len(balls), "duplicate ball"
    assert set(names) == set(port_names), "IO_LOC/IO_PORT mismatch"

    union = {n for n, _ in std_locs} | {n for n, _ in rgb_locs}
    assert set(names) == union, "merged CST is not the union of the two sources"
    assert not ({n for n, _ in std_locs} & {n for n, _ in rgb_locs})
    assert not ({b.lower() for _, b in std_locs} &
                {b.lower() for _, b in rgb_locs})

    exposed = _wrapper_bits(WRAPPER)
    assert len(exposed) == 40
    assert len(set(exposed)) == 40
    assert set(names) == set(exposed), "wrapper/CST port sets differ"


def test_cst_checker_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(CHECKER)],
        cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CST CHECK: PASS" in result.stdout


def test_recipe_is_the_board_artifact_not_the_measurement_top() -> None:
    text = RECIPE.read_text(encoding="utf-8")
    assert "VGA/RGB666 BOARD ARTIFACT" in text
    assert "NOT THE MEASUREMENT TOP" in text
    assert "besm6_tang138k_vga_board_8m33.ys" in text
    assert "besm6_tang138k_vga_board_top" in text
    assert "besm6_tang138k.f" in text
    assert "BESM6_NO_HOSTED_MATH=1" in text
    assert "brams_map_gw5a.v" in text
    assert "abc9 -maxlut 8 -W 500" in text
    assert "setundef -zero" in text
    assert "besm6_tang138k_vga_board_8m33.json" in text
    assert "stat-8m33-vga-board.json" in text
    # The measurement top/JSON must not be selected (the header may still
    # mention the measurement recipe by name for context).
    assert "--top besm6_tang138k_full_meas_8m33_top" not in text
    assert "besm6_tang138k_full_meas_8m33.json" not in text


def test_harness_selects_the_vga_board_profile_and_sdc() -> None:
    text = HARNESS.read_text(encoding="utf-8")
    assert "'8m33_vga'" in text
    assert "'vga_board'" in text
    assert "besm6_tang138k_vga_board_8m33.ys" in text
    assert "tang138k_dock_vga_rgb666.cst" in text
    assert "besm6_tang138k_vga_board_top" in text
    assert "tang138k_8m33.sdc" in text
    assert "RequireTimingGate" in text
    assert "KeepRoutedJson" in text
    assert "check_timing_domains.py" in text
    assert "check_sdc_pins.py" in text
    # The board path must pass -Sdc, not -NoSdc.
    assert "'-Sdc', $Sdc" in text


def test_run_checks_validates_cst_and_elaborates_the_board_top() -> None:
    text = RUN_CHECKS.read_text(encoding="utf-8")
    assert "tools/check_board_cst.py" in text
    assert "icarus-138k-vga-board" in text
    assert "besm6_tang138k_vga_board_check" in text
    assert "icarus-138k-vga-board-top" in text
    assert "besm6_tang138k_vga_board_top" in text
