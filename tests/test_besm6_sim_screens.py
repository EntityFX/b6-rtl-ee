"""Simulation screenshot gallery checks.

These are source/artifact checks only: the PNGs were produced by an Icarus
Verilog run of ``sv/tb/tb_besm6_sim_capture.sv``.  No board, VGA connector or
timing sign-off is claimed.

The dimensions are read from the PNG IHDR chunk so the check has no Pillow
dependency.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "docs" / "images" / "sim"

IMAGES = [
    "acpu-128col-sim.png",
    "acpu-128col-scroll-sim.png",
    "acpu-128col-scrollback-sim.png",
    "terminal-sim.png",
    "debug-sim.png",
    "mem-sim.png",
    "mem-80x30-sim.png",
    "menu-128x48-sim.png",
    "menu-80x30-sim.png",
    "full-frame-sync-de-zero-x-sim.png",
]


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a PNG"
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    return width, height


def test_gallery_files_and_labels() -> None:
    manifest = (SIM / "manifest.txt").read_text(encoding="utf-8")
    lowered = manifest.lower()
    assert "simulation render, not a hardware capture" in lowered
    assert "python -X utf8 tools/capture_sim_screens.py" in manifest
    assert "KNOWN OPEN BUG" not in manifest
    assert "still repeats" not in manifest
    assert "Actual-PNG MENU-128 check:" in manifest
    assert "max_nonblack_row=247" in manifest
    assert "nonblack_rows_>=250=0" in manifest
    assert "PASS" in manifest
    assert "MENU in both" in manifest
    assert "simulated 194-entry snapshot with FAT OK" in manifest
    assert "DEBUG > MEMORY in both geometries" in manifest
    assert "records 114..159" in manifest
    assert "records 68..113" in manifest
    assert "46 rows of scrollback" in manifest
    assert "ACPU_HIST_PAGES=2" in manifest
    assert "12 DPX9B + 12 DPB" in manifest
    assert "octal" in manifest
    assert "pre-octal" not in manifest
    assert "3 octal words per row x 16 rows" in manifest
    assert "5 x 24" in manifest

    for name in IMAGES:
        path = SIM / name
        assert path.is_file(), f"missing {path}"
        # 640x480 frame + 40-pixel label band.
        assert _png_size(path) == (640, 520)
        assert name in manifest, f"{name} is not described in manifest.txt"


def test_capture_harness_exists() -> None:
    assert (ROOT / "sv" / "tb" / "tb_besm6_sim_capture.sv").is_file()
    assert (ROOT / "tools" / "capture_sim_screens.py").is_file()
