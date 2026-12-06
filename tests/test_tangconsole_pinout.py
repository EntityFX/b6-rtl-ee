"""Source checks for the public-pinout research and the RGB666 CST proposal.

Read-only: no Yosys/nextpnr/Verilator run.  These tests only verify that the
proposed CST uses the documented Sipeed ball set (18 RGB666 + pclk/DE/HS/VS)
and that the document keeps the source URLs, the K14 HDMI correction and the
explicit UNKNOWN list.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CST = ROOT / "fpga" / "tang138k" / "tang138k_dock_rgb666_lcd.cst"
DOC = ROOT / "docs" / "tangconsole-138k-pinout.md"


def _loc_pairs(text: str) -> list[tuple[str, str]]:
    return re.findall(r'IO_LOC\s+"([^"]+)"\s+([^;]+);', text)


def test_cst_maps_the_documented_rgb666_set() -> None:
    text = CST.read_text(encoding="utf-8")
    pairs = _loc_pairs(text)
    names = [n for n, _ in pairs]
    balls = [b.strip() for _, b in pairs]

    for n in range(23, 17, -1):
        assert f"rgb_o[{n}]" in names
    for n in range(15, 9, -1):
        assert f"rgb_o[{n}]" in names
    for n in range(7, 1, -1):
        assert f"rgb_o[{n}]" in names
    for name in ("pclk_o", "de_o", "hsync_o", "vsync_o"):
        assert name in names

    assert len(pairs) == 22
    assert len(balls) == len(set(balls)), "duplicate ball in proposal"
    assert "PROPOSAL" in text
    assert "not a VGA connector" in text.lower() or "not a vga connector" in text.lower()
    # Exact official example balls for a few anchors.
    loc = {n: b for n, b in pairs}
    assert loc["pclk_o"] == "L19"
    assert loc["de_o"] == "L14"
    assert loc["hsync_o"] == "N20"
    assert loc["vsync_o"] == "L15"
    assert loc["rgb_o[23]"] == "K21"
    assert loc["rgb_o[15]"] == "L18"
    assert loc["rgb_o[7]"] == "M20"
    assert loc["rgb_o[2]"] == "M18"


def test_doc_keeps_sources_and_unknowns() -> None:
    text = DOC.read_text(encoding="utf-8")
    for url in (
        "https://wiki.sipeed.com/hardware/en/tang/tang-mega-138k/mega-138k.html",
        "https://wiki.sipeed.com/hardware/en/tang/tang-console/mega-console.html",
        "https://github.com/sipeed/TangMega-138K-example/issues/6",
        "https://github.com/sipeed/TangMega-138K-example/blob/main/lcd_rgb666_screen/eda_proj/src/eda_proj.cst",
        "https://github.com/sipeed/TangMega-138K-example/blob/main/dvp_rgb/ov5640_480_272/src/top.cst",
    ):
        assert url in text, url
    # HDMI factory correction: K14 is the official psV; K13 is the 60K/stale one.
    assert "K14" in text
    assert "K13" in text
    # Explicit unknowns and the 45/15 split.
    assert "UNKNOWN" in text
    assert "45 / 60" in text
    assert "15 / 60" in text
    assert "tang138k_dock_vga_pmod.cst" in text
    assert "tang138k_dock_rgb666_lcd.cst" in text
