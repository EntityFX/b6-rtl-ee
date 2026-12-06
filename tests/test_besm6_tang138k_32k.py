"""Tang 138K 32K main-memory profile (8.33 MHz SoC / 25 MHz pixel).

Source checks only; no Yosys/P&R/Verilator run.  The profile is a real
32768-word BESM-6 machine (MEM_PROFILE=0), not a debug stub: it keeps the
full 128x48 video, SD/FAT menu + media, print, UART/keys/timer/RTC and the
same clock profile as the 64K 8m33 top.  It is also the routing/fmax
experiment that frees 96 main BSRAM blocks.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FPGA = ROOT / "fpga" / "tang138k"
TOP = FPGA / "besm6_tang138k_full_8m33_32k_top.sv"
TOP64 = FPGA / "besm6_tang138k_full_8m33_top.sv"
FULL_TOP = FPGA / "besm6_tang138k_full_top.sv"
VGA_TOP = FPGA / "besm6_tang138k_vga_board_top.sv"
RECIPE = FPGA / "besm6_tang138k_full_meas_8m33_32k.ys"
FILELIST = FPGA / "besm6_tang138k.f"
CHECKS = FPGA / "check_wrappers.sv"
RUN_CHECKS = FPGA / "run_checks.ps1"
HARNESS = FPGA / "run_138k_full.ps1"
SDC = FPGA / "tang138k_8m33.sdc"


def _ports(path: Path, module: str) -> list[tuple[str, str, str]]:
    text = path.read_text(encoding="utf-8")
    pattern = rf"module\s+{re.escape(module)}\b\s*(#\s*\(.*?\)\s*)?\((.*?)\)\s*;"
    m = re.search(pattern, text, re.S)
    assert m is not None, f"module {module} not found in {path}"
    body = m.group(2)
    ports: list[tuple[str, str, str]] = []
    for port in re.finditer(
        r"(input|output)\s+logic\s+(\[[^\]]+\])?\s*(\w+)", body
    ):
        direction, rng, name = port.groups()
        ports.append((direction, rng or "", name))
    return ports


def test_32k_top_is_a_real_machine_with_the_same_ports() -> None:
    text = TOP.read_text(encoding="utf-8")

    # MEM_PROFILE=0 is the only memory change from the 64K 8m33 top.
    assert ".MEM_PROFILE (0)" in text
    assert ".MEM_PROFILE(1)" not in text
    assert "32768" in text
    assert "not a debug stub" in text
    # Full machine, same clock profile and video configuration.
    assert ".CLK_HZ      (8_333_333)" in text
    assert ".SOC_CLK_DIV (6)" in text
    assert ".VIDEO_ENABLE(1'b1)" in text
    assert ".VIDEO_COMPACT(1'b0)" in text
    assert ".VIDEO_WIDE128(1'b1)" in text
    assert ".PLL_IMPL    (0)" in text
    for feature in ("SD_MENU=1", "DRUM_ON_SD=1", "128x48", "25.000 MHz",
                    "8.333 MHz"):
        assert feature in text, feature

    # The port list is exactly the 64K 8m33 top's port list.
    assert _ports(TOP, "besm6_tang138k_full_8m33_32k_top") == _ports(
        TOP64, "besm6_tang138k_full_8m33_top"
    )


def test_full_top_and_vga_wrapper_are_memory_parameterised() -> None:
    full = FULL_TOP.read_text(encoding="utf-8")
    assert "parameter int          MEM_PROFILE    = 1" in full
    assert ".MEM_PROFILE(MEM_PROFILE)" in full
    assert "0 = 32768 x 48" in full

    vga = VGA_TOP.read_text(encoding="utf-8")
    assert "parameter int MEM_PROFILE = 1" in vga
    assert ".MEM_PROFILE (MEM_PROFILE)" in vga
    # The 6:6:6 VGA port set is unchanged by the memory profile.
    assert "output logic [5:0]  rgb6_r" in vga


def test_32k_recipe_keeps_the_8m33_abc9_flow() -> None:
    text = RECIPE.read_text(encoding="utf-8")

    # Same measurement top and 8.333 MHz clocks; only MEM_PROFILE changes.
    assert "--top besm6_tang138k_full_meas_8m33_top" in text
    assert "chparam -set MEM_PROFILE 0" in text
    assert "SOC_CLK_DIV 6" in text and "CLK_HZ 8333333" in text
    assert "-D BESM6_NO_HOSTED_MATH=1" in text
    # Gowin ABC9 flow, GW5A BRAM map, undef tie-off.
    assert "abc9 -maxlut 8 -W 500" in text
    assert "brams_map_gw5a.v" in text
    assert "memory_libmap -lib +/gowin/lutrams.txt -lib +/gowin/brams.txt" in text
    assert "setundef -zero" in text
    # CLKDIV2 state is the same as 8m33: retained but not enabled.
    assert "BESM6_GOWIN_CLKDIV2" in text
    assert "NOT enabled" in text
    # The recipe names its own log/json outputs.
    assert "besm6_tang138k_full_meas_8m33_32k.json" in text
    assert "stat-8m33-32k.json" in text
    # Expected BSRAM accounting is documented in the header.
    assert "96 SP blocks" in text
    assert "~139/340" in text


def test_32k_profile_is_in_build_checks_and_harness() -> None:
    filelist = FILELIST.read_text(encoding="utf-8")
    checks = CHECKS.read_text(encoding="utf-8")
    run_checks = RUN_CHECKS.read_text(encoding="utf-8")
    harness = HARNESS.read_text(encoding="utf-8")

    assert "fpga/tang138k/besm6_tang138k_full_8m33_32k_top.sv" in filelist
    assert "module besm6_tang138k_full_8m33_32k_check;" in checks
    assert "besm6_tang138k_full_8m33_32k_top dut ();" in checks
    assert "icarus-138k-full-8m33-32k" in run_checks
    assert "besm6_tang138k_full_8m33_32k_check" in run_checks

    # Harness profile wiring: recipe, 8.333 MHz target, same 8m33 SDC.
    assert "'8m33_32k'" in harness
    assert "besm6_tang138k_full_meas_8m33_32k.ys" in harness
    assert "$Freq = 8.333" in harness
    assert "'8m33_32k' { Join-Path $PSScriptRoot 'tang138k_8m33.sdc' }" in harness
    assert "[switch]$RequireTimingGate" in harness
    assert "$KeepRoutedJson" in harness
    # The 32K experiment defaults both on, with an explicit opt-out.
    assert "$RequireTimingGate = $true" in harness
    assert "$KeepRoutedJson = $true" in harness
    # The timing-domain gate reuses the 8m33 clock table.
    assert "$Profile -eq '8m33_vga' -or $Profile -eq '8m33_32k') { '8m33' }" in harness

    # No clock change: the 8m33 SDC still declares the 25 MHz pixel clock.
    sdc = SDC.read_text(encoding="utf-8")
    assert "clk_pix -period  40.000" in sdc
    assert "clk_soc -period 120.000" in sdc
