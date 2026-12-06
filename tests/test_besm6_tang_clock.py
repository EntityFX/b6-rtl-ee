"""Tang 138K clocking-profile checks.

The board used to run both the SoC and pixel domains from one 50/2 stub.  The
full machine does not close at 25 MHz (the measured pre-route estimate is
9.09 MHz), so the stub now has independent dividers:

    clk_pix = 50/2 = 25 MHz (always)
    clk_soc = 50/SOC_CLK_DIV (2/4/5/6 -> 25/12.5/10/8.33 MHz)

This module checks the source contract, runs directed divider simulations
(clock periods, UART bit width, SD identification clock), and verifies that an
illegal divider is rejected at elaboration.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
FPGA = ROOT / "fpga" / "tang138k"


def _find_iverilog() -> tuple[Path, Path] | None:
    candidates: list[Path] = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    temp = Path(tempfile.gettempdir())
    candidates += [
        temp / "iverilog-portable" / "app" / "bin",
        temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class TestClockSource:
    def test_clock_has_independent_dividers(self) -> None:
        text = (RTL / "besm6_tang_clock.sv").read_text(encoding="utf-8")
        assert "parameter int SOC_CLK_DIV = 2" in text
        # Pixel clock is fixed at 50/2; the SoC clock is a separate divider.
        assert "PIX_CLK_DIV = 2" in text
        assert "pix_clk_q <= ~pix_clk_q" in text
        assert "g_soc_div" in text
        assert "soc_clk_q" in text
        # N=2 shares the historical /2 register; N>2 is a separate clock.
        assert "g_soc_shared" in text
        # The stub must free-run through reset.
        assert "free-run through reset" in text
        # Cheap illegal-divider elaboration checks.
        assert "SOC_CLK_DIV must be >= 2" in text

    def test_top_derives_and_propagates_soc_clock(self) -> None:
        text = (RTL / "besm6_tang138k_top.sv").read_text(encoding="utf-8")
        text += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "platform").glob("besm6_tang138k_*.svh"))
        )
        assert "parameter int BOARD_CLK_HZ      = 50_000_000" in text
        assert "parameter int SOC_CLK_DIV       = 2" in text
        assert "STUB_SOC_CLK_HZ = BOARD_CLK_HZ / SOC_CLK_DIV" in text
        assert "STUB_PIX_CLK_HZ = BOARD_CLK_HZ / 2" in text
        # The SoC clock reaches UART/SD/RTC/video timing through these args.
        assert ".SOC_CLK_DIV(SOC_CLK_DIV)" in text
        assert ".CLK_HZ(SOC_CLK_HZ)" in text
        # Both the legacy SD store and the menu path get the real clock.
        assert ".CLK_HZ        (SOC_CLK_HZ)" in text
        assert ".VID_CLK_HZ   (PIX_CLK_HZ)" in text

    def test_soc_complete_propagates_clock_to_rtc(self) -> None:
        text = (RTL / "besm6_soc_complete_top.sv").read_text(encoding="utf-8")
        text += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "soc").glob("*.svh"))
        )
        assert "parameter int CLK_HZ      = 25_000_000" in text
        assert ".CLK_HZ(CLK_HZ)" in text

    def test_sd_divider_is_derived_from_clock(self) -> None:
        spi = (RTL / "besm6_sd_spi_stream.sv").read_text(encoding="utf-8")
        assert "ceil(CLK_HZ / 800_000)" in spi
        store = (RTL / "besm6_media_sd_store.sv").read_text(encoding="utf-8")
        loader = (RTL / "besm6_sd_loader_top.sv").read_text(encoding="utf-8")
        for text in (store, loader):
            assert "SD_DIV_INIT_HALF" in text
            assert "SD_INIT_HZ" in text
            assert "DIV_FAST_HALF(2)" in text or "SD_DIV_FAST_HALF = 2" in text
        # Loader timeouts are wall-clock budgets, not fixed cycle counts.
        assert "64'(CLK_HZ) * 60" in loader
        assert "64'(CLK_HZ) * 2" in loader

    def test_uart_divider_is_rounded_everywhere(self) -> None:
        top = (RTL / "besm6_tang138k_top.sv").read_text(encoding="utf-8")
        top += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "platform").glob("besm6_tang138k_*.svh"))
        )
        uart_key = (RTL / "input" / "besm6_uart_key.sv").read_text(encoding="utf-8")
        loader = (RTL / "besm6_sd_loader_top.sv").read_text(encoding="utf-8")
        assert "(SOC_CLK_HZ + UART_BAUD_EFF / 2)" in top
        assert "(CLK_HZ + BAUD_EFF / 2)" in uart_key
        assert "(CLK_HZ + BAUD_EFF / 2)" in loader

    def test_recommended_profile_wrapper(self) -> None:
        text = (FPGA / "besm6_tang138k_full_8m33_top.sv").read_text(
            encoding="utf-8"
        )
        assert ".SOC_CLK_DIV (6)" in text
        assert ".CLK_HZ      (8_333_333)" in text
        # The pixel clock is never lowered with the SoC clock.
        assert "25.000 MHz" in text

    def test_optional_20m_pll_profile(self) -> None:
        text = (FPGA / "besm6_tang138k_full_20m_pll_top.sv").read_text(
            encoding="utf-8"
        )
        assert ".CLK_HZ         (20_000_000)" in text
        assert ".VIDEO_CLK_HZ   (25_175_000)" in text
        assert ".PLL_IMPL       (1)" in text
        # The integer stub cannot make a true 20 MHz clock (2.5-cycle period).
        assert "2.5 input cycles" in text
        assert "shortest period is therefore 40 ns = 25 MHz" in text
        # Derived dividers named in the header (round-to-nearest UART).
        assert "UART 174" in text
        assert "SD init half 25" in text
        assert "RTC 2 000 000" in text

    def test_intermediate_16m67_profile(self) -> None:
        text = (FPGA / "besm6_tang138k_full_16m67_top.sv").read_text(
            encoding="utf-8"
        )
        assert ".SOC_CLK_DIV (3)" in text
        assert ".CLK_HZ      (16_666_666)" in text
        assert ".PLL_IMPL    (0)" in text
        assert "16.667 MHz" in text
        # Pixel clock stays 25 MHz; intermediate step, not a PLL profile.
        assert "25.000 MHz" in text
        assert "145" in text
        assert "387.6 kHz" in text
        assert "1 666 666" in text
        # Elaboration of the full wrapper is covered by run_checks.ps1.
        assert "besm6_tang138k_full_16m67_top" in (
            ROOT / "fpga" / "tang138k" / "besm6_tang138k.f"
        ).read_text(encoding="utf-8")
        assert "besm6_tang138k_full_16m67_check" in (
            FPGA / "check_wrappers.sv"
        ).read_text(encoding="utf-8")

    def test_16m67_derived_dividers(self) -> None:
        # Same formulas as besm6_tang138k_top / besm6_sd_loader_top.
        clk_hz = 50_000_000 // 3          # 16_666_666
        baud = 115200
        uart_div = (clk_hz + baud // 2) // baud
        sd_half = (clk_hz + 799_999) // 800_000
        sd_sclk = clk_hz / (2 * sd_half + 1)
        rtc_div = clk_hz // 10
        assert uart_div == 145
        actual_baud = clk_hz / uart_div
        assert abs(actual_baud - baud) / baud < 0.005
        assert sd_half == 21
        assert 380_000 < sd_sclk < 400_000
        assert rtc_div == 1_666_666

    def test_20m_derived_dividers(self) -> None:
        # Same formulas as besm6_tang138k_top / besm6_sd_loader_top.
        clk_hz = 20_000_000
        baud = 115200
        uart_div = (clk_hz + baud // 2) // baud
        sd_half = (clk_hz + 799_999) // 800_000
        sd_sclk = clk_hz / (2 * sd_half + 1)
        rtc_div = clk_hz // 10
        assert uart_div == 174
        assert sd_half == 25
        assert 390_000 < sd_sclk < 400_000
        assert rtc_div == 2_000_000

    def test_sdc_matches_clock_tree(self) -> None:
        text = (FPGA / "tang138k.sdc").read_text(encoding="utf-8")
        assert "u_clock/pix_clk_q" in text
        assert "u_clock/g_soc_div.soc_clk_q" in text
        assert "-divide_by 2" in text


class TestClockSimulation:
    def test_divider_and_uart_bit_periods(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "tang_clock.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_tang_clock",
                "-I", str(RTL), "-o", str(image),
                str(RTL / "besm6_tang_clock.sv"),
                str(RTL / "besm6_uart.sv"),
                str(TB / "tb_besm6_tang_clock.sv"),
            ],
            cwd=ROOT, capture_output=True, text=True, errors="replace",
            timeout=300,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=300,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_TANG_CLOCK PASS" in out, out[-4000:]
        assert "CLK_FAIL" not in out, out[-4000:]
        # The profile frequencies and the round-to-nearest 115200 dividers.
        assert "div2=25000000Hz" in out
        assert "div3=16666666Hz" in out
        assert "div6=8333333Hz" in out
        assert "UART_DIV div2=217 div3=145 div4=109 div5=87 div6=72" in out
        assert "UART_DIV20 div20=174" in out
        # Explicit /3 evidence: 60 ns SoC, 40 ns pixel, 145*60 ns UART bit.
        assert "CLK_OK clk_soc_div3 = 60000" in out
        assert "CLK_OK clk_pix_div3 = 40000" in out
        assert "CLK_OK uart_div3_bit = 8700000" in out

    def test_sd_init_divider(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "tang_sd_div.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_sd_spi_divider",
                "-I", str(RTL), "-o", str(image),
                str(RTL / "besm6_tang_clock.sv"),
                str(RTL / "besm6_sd_spi.sv"),
                str(TB / "tb_besm6_sd_spi_divider.sv"),
            ],
            cwd=ROOT, capture_output=True, text=True, errors="replace",
            timeout=300,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=300,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_SD_SPI_DIVIDER PASS" in out, out[-4000:]
        assert "SD_DIV_FAIL" not in out, out[-4000:]
        assert "25MHz=32 16.67MHz=21 12.5MHz=16 10MHz=13 8.33MHz=11" in out
        assert "20MHz=25" in out
        # Explicit /3 SD evidence: half=21, high=21*60 ns, low=22*60 ns.
        assert "SD_DIV_OK sd_init_high_soc3 = 1260000" in out
        assert "SD_DIV_OK sd_init_low_soc3 = 1320000" in out

    def test_illegal_divider_is_rejected(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        top = tmp_path / "illegal_div_top.sv"
        top.write_text(
            "module illegal_div_top;\n"
            "  logic c, r, s, p, p5, l, st;\n"
            "  besm6_tang_clock #(.SOC_CLK_DIV(1)) dut (\n"
            "    .clk_50m_i(c), .rst_i(r), .clk_soc_o(s), .clk_pix_o(p),\n"
            "    .clk_pix_5x_o(p5), .pll_locked_o(l), .clock_stub_o(st));\n"
            "  initial begin c=0; r=1; #10; $finish; end\n"
            "endmodule\n",
            encoding="utf-8",
        )
        image = tmp_path / "illegal_div.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "illegal_div_top",
                "-o", str(image),
                str(RTL / "besm6_tang_clock.sv"), str(top),
            ],
            cwd=ROOT, capture_output=True, text=True, errors="replace",
            timeout=120,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=120,
        )
        out = run.stdout + run.stderr
        assert "SOC_CLK_DIV must be >= 2" in out, out[-2000:]
        # Icarus reports $error at time 0 but does not change the exit code.
        assert run.returncode == 0, out[-2000:]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
