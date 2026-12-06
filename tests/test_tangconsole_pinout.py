"""Source checks for the public-pinout research and the RGB666 board wrapper.

Read-only: no Yosys/nextpnr/P&R/Verilator run.  These tests verify that the
proposed CST uses the documented Sipeed ball set (18 RGB666 + pclk/DE/HS/VS),
that the VGA board top exposes exactly the 40 documented VGA-path bits with a
6:6:6 upper-bit mapping, and that the document keeps the source URLs, the K14
HDMI correction and the explicit UNKNOWN list.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CST = ROOT / "fpga" / "tang138k" / "tang138k_dock_rgb666_lcd.cst"
DOC = ROOT / "docs" / "tangconsole-138k-pinout.md"
WRAPPER = ROOT / "fpga" / "tang138k" / "besm6_tang138k_vga_board_top.sv"
FILELIST = ROOT / "fpga" / "tang138k" / "besm6_tang138k.f"
CHECKS = ROOT / "fpga" / "tang138k" / "check_wrappers.sv"
RUN_CHECKS = ROOT / "fpga" / "tang138k" / "run_checks.ps1"


def _loc_pairs(text: str) -> list[tuple[str, str]]:
    return re.findall(r'IO_LOC\s+"([^"]+)"\s+([^;]+);', text)


def _wrapper_ports(text: str) -> list[tuple[str, str, tuple[int, int] | None]]:
    """Return (direction, name, bit-range) for each ANSI port declaration."""
    header = text.split(") (", 1)[1].split(");", 1)[0]
    ports: list[tuple[str, str, tuple[int, int] | None]] = []
    for m in re.finditer(
        r"(input|output)\s+logic\s+(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*(\w+)",
        header,
    ):
        direction, _rng, msb, lsb, name = m.groups()
        bits = (int(msb), int(lsb)) if msb is not None else None
        ports.append((direction, name, bits))
    return ports


def test_cst_maps_the_documented_rgb666_set() -> None:
    text = CST.read_text(encoding="utf-8")
    pairs = _loc_pairs(text)
    names = [n for n, _ in pairs]
    balls = [b.strip() for _, b in pairs]

    for channel in ("r", "g", "b"):
        for bit in range(6):
            assert f"rgb6_{channel}[{bit}]" in names
    for name in ("pclk_o", "de_o", "hsync_o", "vsync_o"):
        assert name in names
    # The CST now targets the wrapper's 6-bit ports, not the internal rgb_o bus.
    assert not any(n.startswith("rgb_o[") for n in names)

    assert len(pairs) == 22
    assert len(balls) == len(set(balls)), "duplicate ball in proposal"
    assert "PROPOSAL" in text
    assert "vga is not a dock connector" in text.lower()
    # Exact official example balls for a few anchors.
    loc = {n: b for n, b in pairs}
    assert loc["pclk_o"] == "L19"
    assert loc["de_o"] == "L14"
    assert loc["hsync_o"] == "N20"
    assert loc["vsync_o"] == "L15"
    assert loc["rgb6_r[5]"] == "K21"
    assert loc["rgb6_r[0]"] == "G18"
    assert loc["rgb6_g[5]"] == "L18"
    assert loc["rgb6_g[0]"] == "K18"
    assert loc["rgb6_b[5]"] == "M20"
    assert loc["rgb6_b[0]"] == "M18"


def test_wrapper_exposes_the_documented_vga_path() -> None:
    text = WRAPPER.read_text(encoding="utf-8")
    ports = _wrapper_ports(text)
    by_name = {name: (direction, bits) for direction, name, bits in ports}

    standard = {
        "clk_50m_i": 1,
        "dock_rst_n_i": 1,
        "uart_rx_i": 1,
        "uart_tx_o": 1,
        "sd_sclk_o": 1,
        "sd_mosi_o": 1,
        "sd_miso_i": 1,
        "sd_cs_n_o": 1,
        "key_i": 2,
        "led_o": 8,
    }
    rgb_path = {
        "pclk_o": 1,
        "hsync_o": 1,
        "vsync_o": 1,
        "de_o": 1,
        "rgb6_r": 6,
        "rgb6_g": 6,
        "rgb6_b": 6,
    }

    def _width(bits: tuple[int, int] | None) -> int:
        return 1 if bits is None else abs(bits[0] - bits[1]) + 1

    assert set(by_name) == set(standard) | set(rgb_path)
    for name, width in {**standard, **rgb_path}.items():
        assert _width(by_name[name][1]) == width, name

    standard_bits = sum(standard.values())
    rgb_bits = sum(rgb_path.values())
    assert standard_bits == 18
    assert rgb_bits == 22
    # 40 exposed = 18 standard + 22 RGB666.  The 45 documented Dock bits also
    # include 5 HDMI P/PSV bits; this wrapper deliberately drops those.
    assert standard_bits + rgb_bits == 40

    # No PS/2, page-select, TMDS/HPD or internal 24-bit bus as a board port.
    for forbidden in ("ps2_clk_i", "ps2_data_i", "page_sel_o", "hpd_en_o",
                      "tmds_d_p_o", "tmds_d_n_o", "tmds_clk_p_o",
                      "tmds_clk_n_o", "rgb_o"):
        assert forbidden not in by_name

    # RGB6 is the upper six bits of each full 8-bit channel.
    assert "assign rgb6_r = rgb[23:18];" in text
    assert "assign rgb6_g = rgb[15:10];" in text
    assert "assign rgb6_b = rgb[7:2];" in text

    # Full-machine feature profile, matching besm6_tang138k_full_8m33_top.
    assert ".VIDEO_ENABLE(1'b1)" in text
    assert ".VIDEO_COMPACT(1'b0)" in text
    assert ".VIDEO_WIDE128(1'b1)" in text
    assert "CLK_HZ      = 8_333_333" in text
    assert "SOC_CLK_DIV = 6" in text

    # Ties documented in the wrapper and implemented in the instantiation.
    assert "key_i[2]      -> 1'b1" in text
    assert "ps2_clk_i     -> 1'b1" in text
    assert "ps2_data_i    -> 1'b1" in text
    assert ".key_i       ({1'b1, key_i})" in text
    assert ".ps2_clk_i   (1'b1)" in text
    assert ".ps2_data_i  (1'b1)" in text
    assert ".page_sel_o  ()" in text


def test_wrapper_is_in_the_build_and_check_lists() -> None:
    filelist = FILELIST.read_text(encoding="utf-8")
    checks = CHECKS.read_text(encoding="utf-8")
    run_checks = RUN_CHECKS.read_text(encoding="utf-8")

    assert "fpga/tang138k/besm6_tang138k_vga_board_top.sv" in filelist
    assert "module besm6_tang138k_vga_board_check;" in checks
    assert "besm6_tang138k_vga_board_top dut ();" in checks
    assert "icarus-138k-vga-board" in run_checks
    assert "besm6_tang138k_vga_board_check" in run_checks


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
    # The wrapper and its 40 = 45 - 5 HDMI accounting.
    assert "besm6_tang138k_vga_board_top.sv" in text
    assert "40 / 60" in text
    assert "5 HDMI" in text
