"""Clock-domain-crossing verification for the Tang video/UI integration.

Two layers:

* source checks -- the CDC policy (two-flop toggle synchronizers, bundled-data
  hold, joint reset, rate-limited status bundle) is present in the RTL;
* simulation -- ``sv/tb/tb_besm6_cdc_stress.sv`` runs the two CDC primitives
  with a 33 MHz SoC clock and a 25 MHz pixel clock (non-integer ratio, random
  phase), then with a slower/irregular pixel clock, and with resets asserted in
  one or both domains.

These are simulation checks only.  There is no formal CDC proof, no
metastability model, no board measurement and no synthesis/STA claim.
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
DOCS = ROOT / "docs"

CDC_RTL = [
    RTL / "besm6_cdc_char_fifo.sv",
    RTL / "besm6_cdc_bundle.sv",
]

STRESS_TB = TB / "tb_besm6_cdc_stress.sv"

STRESS_SOURCES = [
    RTL / "besm6_cdc_char_fifo.sv",
    RTL / "besm6_cdc_bundle.sv",
    STRESS_TB,
]

# Sources needed to lint the Tang video/UI top itself.
UI_SOURCES = [
    RTL / "besm6_video_pkg.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_font8x16.sv",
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
        Path("C:/tools/b6-toolchain/iverilog-portable/app/bin"),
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


def _find_verilator() -> tuple[Path, Path] | None:
    """Return (verilator_bin, verilator_root) if a usable 5.x is present."""
    candidates: list[Path] = []
    env_bin = os.environ.get("VERILATOR_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("verilator_bin")
    if which:
        candidates.append(Path(which))
    suite = Path("C:/tools/b6-toolchain/oss-cad-suite")
    candidates.append(suite / "bin" / "verilator_bin.exe")
    for binary in candidates:
        if not binary.is_file():
            continue
        root = binary.parent.parent / "share" / "verilator"
        if not (root / "include" / "verilated_std.sv").is_file():
            root = Path(os.environ.get("VERILATOR_ROOT", ""))
        if (root / "include" / "verilated_std.sv").is_file():
            return binary, root
    return None


def _verilator_env(binary: Path, root: Path) -> dict[str, str]:
    """Environment that lets verilator_bin find its DLLs on Windows."""
    env = dict(os.environ, VERILATOR_ROOT=str(root))
    search = [
        binary.parent,
        binary.parent.parent / "lib",
        binary.parent.parent / "bin",
    ]
    path = os.pathsep.join(str(p) for p in search if p.is_dir())
    if path:
        env["PATH"] = path + os.pathsep + env.get("PATH", "")
    return env


class TestCdcSource:
    def test_files_exist(self) -> None:
        for path in [*CDC_RTL, STRESS_TB, DOCS / "verification.md"]:
            assert path.is_file(), f"missing {path}"

    def test_char_fifo_policy(self) -> None:
        text = (RTL / "common" / "besm6_cdc_char_fifo.sv").read_text(encoding="utf-8")
        for token in (
            "two-phase",
            "bundled-data",
            "send_toggle_q",
            "ack_toggle_q",
            "send_meta_q",
            "ack_meta_q",
            "dst_seen_q",
            "send_busy_q",
            "src_full",
            "dst_ready",
        ):
            assert token in text, f"missing char-FIFO token {token!r}"
        # Only the toggle bits may be metastable sources.
        assert "only the two toggle bits are metastability sources" in text

    def test_bundle_policy_and_rate_limit(self) -> None:
        text = (RTL / "common" / "besm6_cdc_bundle.sv").read_text(encoding="utf-8")
        for token in (
            "toggle_meta_q",
            "toggle_sync_q",
            "dst_seen_q",
            "src_hold_q",
            "bundled-data",
            "rate-limit",
        ):
            assert token in text, f"missing bundle token {token!r}"
        assert "4096" in text

    def test_integration_reset_and_rate_limit(self) -> None:
        text = (RTL / "besm6_tang_video_ui.sv").read_text(encoding="utf-8")
        assert "vid_rst_async = vid_rst_i | rst" in text
        # Two character instances (print and terminal) plus the bundle.
        assert "u_print_cdc" in text and "u_term_cdc" in text
        assert text.count("besm6_cdc_char_fifo #(") == 2
        assert "besm6_cdc_bundle" in text
        assert "12'd4095" in text
        assert "4096" in text
        # The pixel reset is released through replicated pixel clock
        # synchronizers, one per destination region.
        assert "besm6_reset_sync" in text
        assert "vid_rst_copy" in text
        assert "g_vid_rst_sync" in text
        # The caller must not issue two adjacent bundle sends: a page change
        # that collides with the 4096-clock tick waits for a holdoff gap,
        # otherwise the toggle can be a one-SoC-clock pulse that a slower
        # pixel clock misses.
        assert "bundle_gap_q" in text
        assert (
            "bundle_send  = (bundle_tick | page_changed | mem_view_changed) &&"
            in text
        )
        assert "bundle_gap_q == 3'd0" in text

    def test_clock_and_input_coupling(self) -> None:
        clk = (RTL / "besm6_tang_clock.sv").read_text(encoding="utf-8")
        assert "free-run through reset" in clk
        # Generic fallback: free-running 50/2 register and a separate SoC
        # divider (see tests/test_besm6_tang_clock.py).
        assert "pix_clk_q <= ~pix_clk_q" in clk
        # Board synthesis uses the Gowin CLKDIV2/CLKDIV hardware dividers; the
        # lone raw DFF+LUT pair was the only raw DFF in the 138K full machine
        # and could not be placed by OSS nextpnr at this density.  The current
        # GW5AST-138C chipdb does not expose placeable CLKDIV2 BELs, so the
        # recipes keep the macro off and use the portable divider; the RTL
        # path and blackbox are retained for a chipdb that supports it.
        assert "BESM6_GOWIN_CLKDIV2" in clk
        assert "CLKDIV2 u_pix_clkdiv2" in clk
        assert (ROOT / "fpga" / "tang138k" / "gowin_clkdiv_blackbox.sv").is_file()
        inp = (RTL / "input" / "besm6_tang_input.sv").read_text(encoding="utf-8")
        assert "All ports are" in inp
        assert "synchronous to clk" in inp

    def test_docs_state_limits(self) -> None:
        text = (DOCS / "verification.md").read_text(encoding="utf-8")
        for phrase in ("formal", "board", "not claimed", "one-sided reset"):
            assert phrase.lower() in text.lower(), f"docs missing {phrase!r}"


class TestCdcSimulation:
    def test_stress(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "cdc_stress.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_cdc_stress",
                "-I", str(RTL), "-o", str(image), *map(str, STRESS_SOURCES),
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
            timeout=900,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out[-4000:]
        assert "TB_BESM6_CDC_STRESS PASS" in out, out[-4000:]
        assert "FAIL" not in out, out[-4000:]
        # Both one-sided reset directions were exercised; either the known
        # out-of-contract corruption or a clean result is acceptable.
        assert (
            "CDC_DST_ONLY_RESET_QUEUE_CORRUPTION" in out
            or "CDC_DST_ONLY_RESET_CLEAN" in out
        ), out[-4000:]
        assert (
            "CDC_SRC_ONLY_RESET_QUEUE_CORRUPTION" in out
            or "CDC_SRC_ONLY_RESET_CLEAN" in out
        ), out[-4000:]
        assert (
            "CDC_BUNDLE_B2B_PULSE_LOST" in out
            or "CDC_BUNDLE_B2B_PULSE_SEEN" in out
        ), out[-4000:]


class TestCdcLint:
    """Verilator lint is advisory and skipped when Verilator is unavailable."""

    def test_lint_cdc_primitives(self, tmp_path: Path) -> None:
        lint = _find_verilator()
        if lint is None:
            pytest.skip("Verilator 5.x not found")
        verilator, root = lint
        env = _verilator_env(verilator, root)
        for top, sources in (
            ("besm6_cdc_char_fifo", [RTL / "besm6_cdc_char_fifo.sv"]),
            ("besm6_cdc_bundle", [RTL / "besm6_cdc_bundle.sv"]),
        ):
            result = subprocess.run(
                [
                    str(verilator), "--lint-only", "-Wall", "-Wno-fatal",
                    f"-I{RTL}", "--top-module", top,
                    *map(str, sources),
                ],
                cwd=tmp_path,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=300,
                env=env,
            )
            out = result.stdout + result.stderr
            assert "%Error" not in out, out
            assert result.returncode == 0, out

    def test_lint_tang_video_ui(self, tmp_path: Path) -> None:
        lint = _find_verilator()
        if lint is None:
            pytest.skip("Verilator 5.x not found")
        verilator, root = lint
        env = _verilator_env(verilator, root)
        result = subprocess.run(
            [
                str(verilator), "--lint-only", "-Wall", "-Wno-fatal",
                f"-I{RTL}", "--top-module", "besm6_tang_video_ui",
                *map(str, UI_SOURCES),
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
            env=env,
        )
        out = result.stdout + result.stderr
        assert "%Error" not in out, out
        assert result.returncode == 0, out


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
