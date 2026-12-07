"""Tang video/UI integration checks.

The source layer verifies that the board tops expose the video/keyboard ports,
that the 60K wrapper selects compact video BSRAM, and that the file lists carry
the new CDC and keyboard modules.  The simulation layer compiles the integration
smoke testbench, which writes print/terminal text, switches pages with UART
F2/F3 and a Dock user key, and measures the VGA pixel stream.

These are simulation checks only: no PLL, HDMI PHY, monitor, PS/2 adapter or
board timing is claimed.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
FPGA = ROOT / "fpga"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_video_pkg.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_font8x16.sv",
    RTL / "besm6_font5x10.sv",
    RTL / "besm6_video_text.sv",
    RTL / "besm6_ps2_rx.sv",
    RTL / "besm6_ui_keys.sv",
    RTL / "besm6_uart_key.sv",
    RTL / "besm6_cdc_char_fifo.sv",
    RTL / "besm6_cdc_word_fifo.sv",
    RTL / "besm6_cdc_bundle.sv",
    RTL / "besm6_debug_mem.sv",
    RTL / "besm6_tang_input.sv",
    RTL / "besm6_tang_clock.sv",
    RTL / "besm6_input_frontend.sv",
    RTL / "besm6_tang_video_ui.sv",
    TB / "tb_besm6_tang_video_ui.sv",
]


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


def tang_top() -> str:
    text = (RTL / "besm6_tang138k_top.sv").read_text(encoding="utf-8")
    return text + "\n" + "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((RTL / "platform").glob("besm6_tang138k_*.svh"))
    )


class TestTangVideoSource:
    def test_files_exist(self) -> None:
        for path in SOURCES:
            assert path.is_file(), f"missing {path}"

    def test_integration_owns_cdc_and_keyboard(self) -> None:
        text = (RTL / "besm6_tang_video_ui.sv").read_text(encoding="utf-8")
        frontend = (RTL / "besm6_input_frontend.sv").read_text(encoding="utf-8")
        assert "besm6_input_frontend" in text
        assert "ENABLE_INPUT" in text
        for token in (
            "besm6_cdc_char_fifo",
            "besm6_cdc_bundle",
            "besm6_video_text",
            "COMPACT_PAGES",
            "menu_names_i",
            "menu_active_i",
            "display_page",
            "besm6_video_dbg_t",
            "toggle handshake",
            "bundled-data toggle CDC",
        ):
            assert token in text, f"missing integration token {token!r}"
        for token in ("besm6_ui_keys", "besm6_ps2_rx", "besm6_uart_key"):
            assert token in frontend, f"missing input token {token!r}"
        # The status bundle is rate-limited, not a raw 33 MHz toggle.
        assert "4096" in text

    def test_shared_tang_top_has_video_ports(self) -> None:
        text = tang_top()
        for port in (
            "input  logic        clk_50m_i",
            "input  logic        dock_rst_n_i",
            "input  logic [2:0]  key_i",
            "input  logic        ps2_clk_i",
            "input  logic        ps2_data_i",
            "output logic        pclk_o",
            "output logic        hsync_o",
            "output logic        vsync_o",
            "output logic        de_o",
            "output logic [23:0] rgb_o",
            "output logic [1:0]  page_sel_o",
            "output logic [2:0]  tmds_d_p_o",
            "output logic        hpd_en_o",
        ):
            assert port in text, f"missing Tang video port {port!r}"
        assert "besm6_tang_clock" in text
        assert "besm6_tang_video_ui" in text
        assert "besm6_hdmi_tx" in text
        assert "VIDEO_COMPACT" in text

    def test_60k_wrapper_selects_compact_video(self) -> None:
        text = (FPGA / "tang60k" / "besm6_tang60k_top.sv").read_text(
            encoding="utf-8"
        )
        assert ".VIDEO_COMPACT(1'b1)" in text
        # PLL_IMPL=0 is the 50/2 stub: CLK_HZ must be 25 MHz or the UART/SD
        # dividers are wrong.  A PLL_IMPL=1 build overrides CLK_HZ=33 MHz.
        assert "parameter int          CLK_HZ         = 25_000_000" in text
        for port in ("clk_50m_i", "dock_rst_n_i", "key_i", "ps2_clk_i",
                     "ps2_data_i", "rgb_o", "hsync_o", "vsync_o", "de_o"):
            assert port in text, f"missing 60K pass-through {port!r}"

    def test_filelists_carry_video_and_cdc(self) -> None:
        for name in ("besm6_tang60k.f", "besm6_tang138k.f"):
            text = ((FPGA / "tang60k" if "60k" in name else FPGA / "tang138k")
                    / name).read_text(encoding="utf-8")
            for module in (
                "besm6_video_pkg.sv",
                "besm6_font8x16.sv",
                "besm6_video_text.sv",
                "besm6_ps2_rx.sv",
                "besm6_ui_keys.sv",
                "besm6_uart_key.sv",
                "besm6_cdc_char_fifo.sv",
                "besm6_cdc_bundle.sv",
                "besm6_tang_clock.sv",
                "besm6_tang_input.sv",
                "besm6_tang_video_ui.sv",
                "besm6_tmds_encoder.sv",
                "besm6_hdmi_tx.sv",
            ):
                assert module in text, f"{name} missing {module}"

    def test_compact_and_full_parameterization(self) -> None:
        text = tang_top()
        assert "parameter bit          VIDEO_COMPACT" in text
        assert ".COMPACT_PAGES(VIDEO_COMPACT)" in text
        ui = (RTL / "besm6_tang_video_ui.sv").read_text(encoding="utf-8")
        assert "parameter bit COMPACT_PAGES = 1'b0" in ui


class TestTangVideoSimulation:
    def test_integration_smoke(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "tang_video_ui.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_tang_video_ui",
                "-I", str(RTL), "-o", str(image), *map(str, SOURCES),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
        )
        assert build.returncode == 0, build.stdout + build.stderr

        run = subprocess.run(
            [str(vvp), str(image)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=600,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_TANG_VIDEO_UI PASS" in out, out[-4000:]
        assert "FAIL" not in out, out[-4000:]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
