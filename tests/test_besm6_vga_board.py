"""VGA board path checks: RTL, placeholder CSTs, elaboration, simulation, synth.

The board-specific VGA pin map is a *placeholder* derived from the published
OV5640 camera-net balls.  These tests prove the RTL/timing/pixel path and the
file contract; they do not prove a physical connector, a DAC, a monitor or a
board fit.  See docs/vga-board.md.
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
COMMON = FPGA / "common"
DOC = ROOT / "docs" / "vga-board.md"

VIDEO_SOURCES = [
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
    RTL / "besm6_vga_444.sv",
    RTL / "besm6_tang_vga_video.sv",
    TB / "tb_besm6_tang_vga_board.sv",
]

# VGA port -> published camera-net ball.  These are camera *nets*, not a
# verified physical 2x20P map.
EXPECTED_VGA_BALLS = {
    "vga_r_o[0]": "AA20",
    "vga_r_o[1]": "AA19",
    "vga_r_o[2]": "T20",
    "vga_r_o[3]": "N15",
    "vga_g_o[0]": "R14",
    "vga_g_o[1]": "R16",
    "vga_g_o[2]": "P15",
    "vga_g_o[3]": "P14",
    "vga_b_o[0]": "AB20",
    "vga_b_o[1]": "AB21",
    "vga_b_o[2]": "Y21",
    "vga_b_o[3]": "AA21",
    "vga_hsync_o": "AB22",
    "vga_vsync_o": "Y22",
    "vga_de_o": "Y13",
}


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


def _find_yosys() -> Path | None:
    candidates: list[Path] = []
    env_bin = os.environ.get("YOSYS_BIN")
    if env_bin:
        path = Path(env_bin)
        candidates.append(path / "yosys.exe" if path.is_dir() else path)
    temp = Path(os.environ.get("TEMP") or tempfile.gettempdir())
    candidates.append(temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin" / "yosys.exe")
    which = shutil.which("yosys")
    if which:
        candidates.append(Path(which))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _yosys_env(yosys: Path) -> dict[str, str]:
    env = os.environ.copy()
    root = yosys.parent.parent
    parts = [str(yosys.parent)]
    lib = root / "lib"
    if lib.is_dir():
        parts.append(str(lib))
    old = env.get("PATH")
    if old:
        parts.append(old)
    env["PATH"] = os.pathsep.join(parts)
    return env


def _port_declarations(text: str, module: str) -> str:
    start = text.index(f"module {module}")
    end = text.index(");", start)
    header = text[start:end]
    return "\n".join(
        line for line in header.splitlines()
        if re.match(r"\s*(input|output)\s", line)
    )


def _parse_cst(text: str) -> tuple[dict[str, str], str]:
    balls = dict(re.findall(r'IO_LOC\s+"([^"]+)"\s+(\w+);', text))
    ports = "\n".join(
        m.group(0) for m in re.finditer(r"^IO_PORT\s+.*$", text, re.MULTILINE)
    )
    return balls, ports


def _final_stat_counts(output: str, top: str) -> dict[str, int]:
    headers = list(re.finditer(rf"^=== {re.escape(top)} ===$", output, re.MULTILINE))
    assert headers, f"no final stat block for {top}"
    block = output[headers[-1].end():]
    counts: dict[str, int] = {}
    for match in re.finditer(r"^\s*(\d+)\s+(\S+)\s*$", block, re.MULTILINE):
        counts[match.group(2)] = int(match.group(1))
    return counts


def _bsram_blocks(counts: dict[str, int]) -> int:
    return sum(counts.get(name, 0) for name in ("DPX9B", "SDPX9B", "SPX9", "SP"))


def _lut4_counts(counts: dict[str, int]) -> int:
    return sum(counts.get(f"LUT{i}", 0) for i in range(1, 5))


def _run_synth(tmp_path: Path, mode: int) -> tuple[dict[str, int], str]:
    yosys = _find_yosys()
    if yosys is None:
        pytest.skip("Yosys not found; set YOSYS_BIN or install OSS CAD Suite")
    script = "\n".join(
        [
            "read_slang -j 1 --unroll-limit 16000 --single-unit --no-proc "
            "-f fpga/common/besm6_tang_vga_video.f "
            f"--top besm6_tang_vga_video -G COMPACT_PAGES={mode}",
            "synth_gowin -family gw5a -top besm6_tang_vga_video -noiopads",
            "stat",
            "",
        ]
    )
    script_path = tmp_path / f"vga_video_{mode}.ys"
    script_path.write_text(script, encoding="ascii")
    result = subprocess.run(
        [str(yosys), "-Q", "-m", "slang", "-s", str(script_path)],
        cwd=ROOT,
        env=_yosys_env(yosys),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=300,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output[-4000:]
    return _final_stat_counts(output, "besm6_tang_vga_video"), output


# ---------------------------------------------------------------------------
# Source / file contract
# ---------------------------------------------------------------------------

def test_required_files_exist() -> None:
    for path in [
        RTL / "besm6_vga_444.sv",
        RTL / "besm6_tang_vga_video.sv",
        RTL / "besm6_tang_vga_board.sv",
        COMMON / "tang_vga_60k.cst",
        COMMON / "tang_vga_138k.cst",
        COMMON / "besm6_tang_vga_video.f",
        COMMON / "besm6_tang_vga.f",
        TB / "tb_besm6_tang_vga_board.sv",
        DOC,
    ]:
        assert path.is_file(), f"missing {path}"


def test_board_wrapper_ports_are_vga_only() -> None:
    text = (RTL / "besm6_tang_vga_board.sv").read_text(encoding="utf-8")
    decls = _port_declarations(text, "besm6_tang_vga_board")
    for forbidden in ("pclk", "page_sel", "tmds", "hpd"):
        assert forbidden not in decls.lower(), forbidden
    for required in (
        "clk_50m_i", "dock_rst_n_i", "uart_rx_i", "uart_tx_o",
        "sd_sclk_o", "sd_mosi_o", "sd_miso_i", "sd_cs_n_o",
        "key_i", "led_o",
        "vga_r_o", "vga_g_o", "vga_b_o",
        "vga_hsync_o", "vga_vsync_o", "vga_de_o",
    ):
        assert required in decls, required


def test_vga_video_wrapper_ports_are_vga_only() -> None:
    text = (RTL / "besm6_tang_vga_video.sv").read_text(encoding="utf-8")
    decls = _port_declarations(text, "besm6_tang_vga_video")
    for forbidden in ("pclk", "page_sel", "tmds", "hpd"):
        assert forbidden not in decls.lower(), forbidden
    for required in (
        "vga_r_o", "vga_g_o", "vga_b_o",
        "vga_hsync_o", "vga_vsync_o", "vga_de_o",
        "print_idle_o", "term_idle_o", "vid_ready_o",
    ):
        assert required in decls, required


def test_vga_444_uses_four_msbs_per_channel() -> None:
    text = (RTL / "besm6_vga_444.sv").read_text(encoding="utf-8")
    assert "rgb_i[23:20]" in text
    assert "rgb_i[15:12]" in text
    assert "rgb_i[7:4]" in text
    assert "vga_hsync_o = hsync_i" in text
    assert "vga_vsync_o = vsync_i" in text
    assert "vga_de_o    = de_i" in text


def test_board_wrapper_selects_compact_by_default_and_supports_full() -> None:
    text = (RTL / "besm6_tang_vga_board.sv").read_text(encoding="utf-8")
    assert "parameter bit          VIDEO_COMPACT         = 1'b1" in text
    assert ".VIDEO_COMPACT        (VIDEO_COMPACT)" in text
    video = (RTL / "besm6_tang_vga_video.sv").read_text(encoding="utf-8")
    assert "parameter bit COMPACT_PAGES = 1'b1" in video
    assert "COMPACT_PAGES(COMPACT_PAGES)" in video


def test_cst_placeholder_banner_and_ball_mapping() -> None:
    for name in ("tang_vga_60k.cst", "tang_vga_138k.cst"):
        text = (COMMON / name).read_text(encoding="utf-8")
        for token in ("PLACEHOLDER", "VERIFY-SCHEMATIC", "UNVERIFIED",
                      "docs/vga-board.md", "not edit"):
            assert token.lower() in text.lower(), (name, token)
        balls, ports = _parse_cst(text)
        for port, ball in EXPECTED_VGA_BALLS.items():
            assert balls.get(port) == ball, (name, port, balls.get(port), ball)
        # The 16th camera ball is deliberately unused.
        assert "AA14" not in balls.values()
        # All VGA pins are 3.3 V.
        vga_ports = "\n".join(
            line for line in ports.splitlines()
            if "vga_" in line
        )
        assert "LVCMOS33" in vga_ports
        assert vga_ports.count("vga_") == len(EXPECTED_VGA_BALLS)


def test_cst_key_bank_matches_som() -> None:
    text60 = (COMMON / "tang_vga_60k.cst").read_text(encoding="utf-8")
    text138 = (COMMON / "tang_vga_138k.cst").read_text(encoding="utf-8")
    assert 'IO_LOC  "key_i[0]" AB13;\nIO_PORT "key_i[0]" IO_TYPE=LVCMOS15' in text60
    assert 'IO_LOC  "key_i[0]" AB13;\nIO_PORT "key_i[0]" IO_TYPE=LVCMOS33' in text138


def test_real_dock_cst_is_not_modified() -> None:
    for path in (
        FPGA / "tang60k" / "tang60k_dock.cst",
        FPGA / "tang138k" / "tang138k_dock.cst",
    ):
        text = path.read_text(encoding="utf-8")
        assert "vga_" not in text, path


def test_filelists_carry_vga_modules() -> None:
    video = (COMMON / "besm6_tang_vga_video.f").read_text(encoding="utf-8")
    board = (COMMON / "besm6_tang_vga.f").read_text(encoding="utf-8")
    for module in ("besm6_vga_444.sv", "besm6_tang_vga_video.sv",
                   "besm6_video_text.sv", "besm6_tang_video_ui.sv"):
        assert module in video
    for module in ("besm6_tang138k_top.sv", "besm6_vga_444.sv",
                   "besm6_tang_vga_video.sv", "besm6_tang_vga_board.sv"):
        assert module in board


def test_docs_record_evidence_and_caveats() -> None:
    text = DOC.read_text(encoding="utf-8")
    for token in (
        "PLACEHOLDER", "VERIFY-SCHEMATIC", "0.7 Vpp", "75 ohm",
        "только uart", "не про монитор", "схем", "11",
        "5", "bsram", "tb_besm6_tang_vga_board", "tang_vga_60k.cst",
    ):
        assert token.lower() in text.lower(), token


# ---------------------------------------------------------------------------
# Elaboration and simulation
# ---------------------------------------------------------------------------

def test_board_wrapper_elaborates(tmp_path: Path) -> None:
    sim = _find_iverilog()
    if sim is None:
        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, _vvp = sim
    image = tmp_path / "vga_board_elab.vvp"
    result = subprocess.run(
        [
            str(iverilog), "-g2012", "-s", "besm6_tang_vga_board",
            "-I", str(RTL), "-o", str(image),
            "-f", "fpga/common/besm6_tang_vga.f",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=300,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out[-4000:]
    # An unconstrained/invalid port or a missing module is a hard error above;
    # Icarus "sorry" notes about always_* constant selects are not errors.
    assert image.is_file()


def test_vga_video_simulation(tmp_path: Path) -> None:
    sim = _find_iverilog()
    if sim is None:
        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, vvp = sim
    image = tmp_path / "vga_board.vvp"
    build = subprocess.run(
        [
            str(iverilog), "-g2012", "-s", "tb_besm6_tang_vga_board",
            "-I", str(RTL), "-o", str(image), *map(str, VIDEO_SOURCES),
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
    assert run.returncode == 0, out[-4000:]
    assert "TB_BESM6_TANG_VGA_BOARD PASS" in out, out[-6000:]
    assert "FAIL" not in out, out[-6000:]
    # The transcript should contain the status line and a visible glyph.
    assert "VGA_CAPTURE" in out
    assert "VGA|" in out


# ---------------------------------------------------------------------------
# Module-level synthesis (mapping only, no fit/P&R)
# ---------------------------------------------------------------------------

def test_vga_video_wrapper_synth_compact_is_4_bsram(tmp_path: Path) -> None:
    counts, output = _run_synth(tmp_path, mode=1)
    lut = _lut4_counts(counts)
    blocks = _bsram_blocks(counts)
    # Measured baseline on the current compact text core.  This is a mapping
    # regression guard, not a device fit: update it together with any video
    # memory-layout change and re-run the full profile build.
    # 2026-12-07: the shared video formatters reduced this from >=9000 to 8702.
    # 2026-12-08: narrow formatter arithmetic reduced it further to 7634.
    assert blocks == 4, (blocks, counts)
    assert 6800 <= lut <= 13000, (lut, counts)
    assert "DPX9B" in output


def test_vga_video_wrapper_synth_full_is_10_bsram(tmp_path: Path) -> None:
    counts, _output = _run_synth(tmp_path, mode=0)
    lut = _lut4_counts(counts)
    blocks = _bsram_blocks(counts)
    # Measured baseline on the current two-page text core (same caveat).
    # 2026-12-08: narrow formatter arithmetic reduced LUT4 from >=10000 to 9209.
    assert blocks == 10, (blocks, counts)
    assert 8500 <= lut <= 16000, (lut, counts)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
