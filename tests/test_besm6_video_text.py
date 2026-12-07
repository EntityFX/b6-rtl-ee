"""Tests for the platform-agnostic BESM-6 text video / UI core.

The simulation test compiles the RTL with Icarus and checks the canonical
framebuffer, the status/debug text, the VGA timing and the pixel stream.  The
source checks run even when Icarus is not installed (the simulation test skips
cleanly).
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
PKG = RTL / "besm6_video_pkg.sv"
FONT = RTL / "besm6_font8x16.sv"
FONT5 = RTL / "besm6_font5x10.sv"
VIDEO = RTL / "besm6_video_text.sv"
TB_TOP = TB / "tb_besm6_video_text.sv"
DOC = ROOT / "docs" / "video-text.md"

SOURCES = [PKG, FONT, FONT5, VIDEO, TB_TOP]

DONE_RE = re.compile(r"TB_BESM6_VIDEO_TEXT DONE errors=0")
CURSOR_RE = re.compile(r"CURSOR ROW=(\d+) COL=(\d+) CELL=([0-9a-fA-F]+)")
SCROLL_STATE_RE = re.compile(r"SCROLL_STATE TOP=(\d+) ROW=(\d+) COL=(\d+)")
HPERIOD_RE = re.compile(r"TIMING HPERIOD (\d+) HLOW (\d+)")
VLOW_RE = re.compile(r"TIMING VLOW (\d+)")
DEPER_RE = re.compile(r"TIMING DEPER (\d+)")
PIX_RE = re.compile(
    r"PIX NONZERO (\d+) BLANK_NONZERO (\d+) X (\d+)"
)
CSCROLL_STATE_RE = re.compile(r"CSCROLL_STATE TOP=(\d+) ROW=(\d+) COL=(\d+)")
CCURSOR_RE = re.compile(r"CCURSOR ROW=(\d+) COL=(\d+) CELL=([0-9a-fA-F]+)")
CTIMING_H_RE = re.compile(r"CTIMING HPERIOD (\d+) HLOW (\d+)")
CTIMING_V_RE = re.compile(r"CTIMING VLOW (\d+)")
CTIMING_DE_RE = re.compile(r"CTIMING DEPER (\d+)")
CPIX_RE = re.compile(r"CPIX NONZERO (\d+) BLANK_NONZERO (\d+) X (\d+)")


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


def _parse_fb(output: str) -> dict[tuple[str, int], str]:
    """Return decoded character rows keyed by (tag, row)."""
    rows: dict[tuple[str, int], str] = {}
    for line in output.splitlines():
        parts = line.split(" ", 3)
        if len(parts) != 4 or parts[0] not in ("FB", "RFB", "CFB", "CRFB"):
            continue
        tag, row_s, body = parts[1], parts[2], parts[3].strip()
        if not row_s.isdigit():
            continue
        cells = [body[i:i + 4] for i in range(0, len(body), 4)]
        chars = []
        for cell in cells:
            if len(cell) != 4 or not re.fullmatch(r"[0-9a-fA-F]{4}", cell):
                chars.append("?")
                continue
            value = int(cell[2:], 16)
            chars.append(chr(value) if 32 <= value < 127 else ".")
        rows[(tag, int(row_s))] = "".join(chars)
    return rows


def _parse_cells(output: str, tag: str, row: int) -> list[int]:
    for line in output.splitlines():
        parts = line.split(" ", 3)
        if len(parts) != 4 or parts[0] not in ("FB", "RFB", "CFB", "CRFB"):
            continue
        if parts[1] != tag or parts[2] != str(row):
            continue
        body = parts[3].strip()
        return [int(body[i:i + 4], 16) for i in range(0, len(body), 4)]
    raise AssertionError(f"missing framebuffer row {tag} {row}")


def video_text() -> str:
    text = (RTL / "besm6_video_text.sv").read_text(encoding="utf-8")
    return text + "\n" + "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((RTL / "video").glob("*.svh"))
    )


class TestVideoSource:
    def test_deliverables_exist(self) -> None:
        for path in (*SOURCES, DOC):
            assert path.is_file(), f"missing {path}"

    def test_include_guards(self) -> None:
        for path in (PKG, FONT, FONT5, VIDEO, TB_TOP):
            text = path.read_text(encoding="utf-8")
            guard = re.search(r"`ifndef\s+(\w+)", text)
            assert guard, f"{path.name}: no include guard"
            assert f"`define {guard.group(1)}" in text
            assert f"`endif  // {guard.group(1)}" in text

    def test_block_ram_style(self) -> None:
        text = video_text()
        assert "always_ff @(posedge clk)" in text
        assert "posedge clk or" not in text, (
            "storage must not use an asynchronous reset"
        )
        assert "logic [FB_STORE_W-1:0] fb [0:FB_CELLS-1];" in text
        assert "logic [PG_STORE_W-1:0] page0_mem [0:ACPU_CELLS-1];" in text
        assert "logic [PG_STORE_W-1:0] page1_mem [0:PAGE_CELLS-1];" in text
        assert "localparam int ACPU_ROWS" in text
        assert "function automatic logic [FB_STORE_W-1:0] fb_store" in text
        assert "function automatic logic [PG_STORE_W-1:0] pg_store" in text
        assert "no asynchronous reset" in text.lower() or "No asynchronous reset" in text

    def test_no_vendor_primitives(self) -> None:
        text = video_text()
        for token in (
            "Gowin", "gw5a", "SB_", "XPM_", "TRELLIS_", "LUT4", "DP16KD",
        ):
            assert token not in text, f"vendor primitive token {token!r} found"

    def test_debug_menu_formatters_leave_scan_path(self) -> None:
        text = video_text()
        assert "logic [15:0] page_ram [0:PAGE_RAM_CELLS-1];" in text
        assert "fb_wdata = page_q;" in text
        # The scan path must not call the wide formatter functions; they are
        # only allowed from page_pre_cell (the vblank format engine).
        assert "debug_char(lr, rnd_col_d)" not in text
        assert "menu_char(lr, rnd_col_d)" not in text
        assert "mem_char(lr, rnd_col_d" not in text
        assert "page_pre_cell" in text

    def test_phy_and_ui_interface(self) -> None:
        text = video_text()
        for port in (
            "input  logic        clk",
            "input  logic        rst",
            "input  logic [31:0] clk_hz_i",
            "input  logic [1:0]  page_sel_i",
            "input  logic        mem_view_i",
            "input  logic [7:0]  print_char_i",
            "input  logic        print_we_i",
            "input  logic [7:0]  term_char_i",
            "input  logic        term_we_i",
            "input  logic        scroll_pgup_i",
            "input  logic        scroll_pgdn_i",
            "input  logic        scroll_home_i",
            "input  logic        scroll_end_i",
            "input  logic [63:0] retired_i",
            "input  logic [63:0] cycles_i",
            "input  logic        core_mode_i",
            "input  logic        halt_i",
            "input  logic        trap_i",
            "input  logic        sd_ok_i",
            "input  logic        fat_ok_i",
            "input  logic [574:0] dbg_i",
            "input  logic [16:0] dump_base_i",
            "input  logic [47:0] dump_rdata_i",
            "input  logic        dump_valid_i",
            "output logic [6:0]  dump_idx_o",
            "output logic        pclk",
            "output logic        hsync",
            "output logic        vsync",
            "output logic        de",
            "output logic [23:0] rgb",
        ):
            assert port in text, f"missing interface: {port}"

    def test_timing_defaults_are_vga_640x480_60(self) -> None:
        text = video_text()
        for token in (
            "parameter int H_VISIBLE = 640",
            "parameter int H_FRONT   = 16",
            "parameter int H_SYNC    = 96",
            "parameter int H_BACK    = 48",
            "parameter int V_VISIBLE = 480",
            "parameter int V_FRONT   = 10",
            "parameter int V_SYNC    = 2",
            "parameter int V_BACK    = 33",
            "parameter int CLK_HZ    = 25175000",
        ):
            assert token in text, f"missing timing default: {token}"

    def test_compact_mode_parameter(self) -> None:
        text = video_text()
        assert "parameter bit COMPACT_PAGES = 1'b0" in text
        assert "localparam int CPAGE_ROWS = 24" in text
        assert "logic [15:0] c_page_mem [0:CPAGE_CELLS-1]" in text
        compact_tb = TB / "tb_besm6_video_text_compact.sv"
        assert compact_tb.is_file()
        assert "COMPACT_PAGES(1'b1)" in compact_tb.read_text(encoding="utf-8")

    def test_font_is_local_and_8x16(self) -> None:
        text = FONT.read_text(encoding="utf-8")
        assert "authored for this project" in text
        assert "besm6_font8x16" in text
        assert "input  logic [3:0] row" in text
        assert "output logic [7:0] bitmap" in text
        assert "8'h41: glyph5x7" in text  # 'A'


class TestVideoSimulation:
    def test_simulation(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip(
                "Icarus not found; set IVERILOG_BIN or install Icarus"
            )
        iverilog, vvp = sim
        image = tmp_path / "video_text.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_video_text",
                "-I", str(RTL), "-o", str(image),
                str(PKG), str(FONT), str(VIDEO), str(TB_TOP),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=180,
        )
        assert build.returncode == 0, build.stdout + build.stderr

        run = subprocess.run(
            [str(vvp), str(image)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert DONE_RE.search(out), out[-4000:]

        fb = _parse_fb(out)

        # ACPU page: GOST transliteration and line feed.
        assert fb[("ACPU", 2)].startswith("AB")
        assert fb[("ACPU", 3)].startswith("VG")

        # Terminal page: 80-column wrap.
        assert fb[("WRAP", 2)] == "A" * 80
        assert fb[("WRAP", 3)].startswith("B")
        assert fb[("WRAP", 3)][1:].strip() == ""

        # Terminal page: circular scroll after 28 full lines.
        assert fb[("SCROLL", 2)].startswith("B")
        assert fb[("SCROLL", 3)].startswith("C")
        assert fb[("SCROLL_LAST", 29)].startswith("Z")
        match = SCROLL_STATE_RE.search(out)
        assert match, "missing scroll state"
        assert tuple(int(x) for x in match.groups()) == (1, 27, 1)

        # Page switch preserves both page memories.
        assert fb[("P0_AGAIN", 2)].startswith("AB")
        assert fb[("P1_AGAIN", 2)].startswith("B")

        # Status bar formatting: grouped octal RET on row 0, CYC on row 1.
        status0 = fb[("STATUS", 0)]
        status1 = fb[("STATUS", 1)]
        assert "BESM-6" in status0
        assert re.search(r"UP \d\d:\d\d:\d\d", status0)
        assert "RET 0 104 421 464 212 531 473 610" in status0
        assert "CPI(h)" in status0
        assert "CORE PIPE" in status1
        assert "SD OK" in status1
        assert "FAT NO" in status1
        assert "RUN" in status1
        assert "PAGE 0 ACPU" in status1
        assert "CYC 1 146 525 674 633 573 577 400" in status1

        # Sequential divider average CPI: 2770 / 1000 = 2 (still labelled hex).
        assert "CPI(h) 0002" in fb[("CPI", 0)]

        # Debug page: one register per line; 80-column two-column fallback.
        assert fb[("DEBUG", 2)].startswith("BESM-6 DEBUG")
        assert "AUXILIARY" in fb[("DEBUG", 2)]
        assert "A 0 022 150 531 704 653" in fb[("DEBUG", 3)]
        assert "PC 11 064" in fb[("DEBUG", 3)]
        assert "Y 7 755 627 246 073 124" in fb[("DEBUG", 4)]
        assert "EA 00 000" in fb[("DEBUG", 4)]
        assert "R 101 010 = 52" in fb[("DEBUG", 5)]
        assert "STG 3" in fb[("DEBUG", 5)]
        assert "C 11 064 ACT 1" in fb[("DEBUG", 6)]
        assert "IRQ 05" in fb[("DEBUG", 6)]
        assert "K 00 012" in fb[("DEBUG", 7)]
        assert "MMU 1" in fb[("DEBUG", 7)]
        assert "H 00 365" in fb[("DEBUG", 8)]
        assert "M0   00 000" in fb[("DEBUG", 9)]
        assert "IR 0 443 212 636 115 274" in fb[("DEBUG", 9)]
        assert "M1   00 001" in fb[("DEBUG", 10)]
        assert "PTE 0 000 000 000 137 357" in fb[("DEBUG", 10)]
        assert "M2   00 002" in fb[("DEBUG", 11)]
        assert "M3   00 003" in fb[("DEBUG", 12)]
        assert "RET 0 000 000 000 000 000 001 750" in fb[("DEBUG", 12)]
        assert "M4   00 004" in fb[("DEBUG", 13)]
        assert "CYC 0 000 000 000 000 000 005 322" in fb[("DEBUG", 13)]
        assert "M5   00 005" in fb[("DEBUG", 14)]
        assert "M6   00 006" in fb[("DEBUG", 15)]
        assert "CPI(h)" in fb[("DEBUG", 15)]
        assert "CORE PIPE" in fb[("DEBUG", 15)]
        assert "SD OK" in fb[("DEBUG", 15)]
        assert "FAT NO" in fb[("DEBUG", 15)]
        assert "M7   00 007" in fb[("DEBUG", 16)]
        assert "HALT 0" in fb[("DEBUG", 16)]
        assert "TRAP 1" in fb[("DEBUG", 16)]
        assert "PAGE 2 DBG" in fb[("DEBUG", 16)]
        assert "M8   00 010" in fb[("DEBUG", 17)]
        assert "M9   00 011" in fb[("DEBUG", 18)]
        assert "M10  00 012" in fb[("DEBUG", 19)]
        assert "M11  00 013" in fb[("DEBUG", 20)]
        assert "M12  00 014" in fb[("DEBUG", 21)]
        assert "M13  00 015" in fb[("DEBUG", 22)]
        assert "M14  00 016" in fb[("DEBUG", 23)]
        assert "M15  00 017" in fb[("DEBUG", 24)]
        assert "M0 = 0 (CONSTANT ZERO, NOT AN INDEX)" in fb[("DEBUG", 25)]
        assert "15-bit" in fb[("DEBUG", 26)]

        # Terminal cursor is a reverse-video block at (row 0, col 5).
        match = CURSOR_RE.search(out)
        assert match, "missing cursor report"
        row, col, cell = int(match.group(1)), int(match.group(2)), int(match.group(3), 16)
        assert (row, col) == (0, 5)
        assert (cell >> 8) == 0x42
        assert fb[("CURSOR_ROW", 2)].startswith("XXXXX")
        cursor_cells = _parse_cells(out, "CURSOR_ROW", 2)
        assert (cursor_cells[5] >> 8) & 0x40

        # Real 640x480 timing and visible pixel stream.
        match = HPERIOD_RE.search(out)
        assert match, "missing H timing"
        assert tuple(int(x) for x in match.groups()) == (800, 96)
        match = VLOW_RE.search(out)
        assert match and int(match.group(1)) == 1600
        match = DEPER_RE.search(out)
        assert match and int(match.group(1)) == 307200
        match = PIX_RE.search(out)
        assert match, "missing pixel report"
        nz, blank_nz, x_pixels = (int(x) for x in match.groups())
        assert nz > 0, "no non-black pixels in the visible stream"
        assert blank_nz == 0, "non-black pixels outside display enable"
        assert x_pixels == 0, "unknown pixels in the RGB stream"

        # The real-timing instance shows the same ACPU text.
        assert fb[("REAL", 2)].startswith("AB")
        assert fb[("REAL", 3)].startswith("VG")


class TestVideoCompactSimulation:
    def test_compact_simulation(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        compact_tb = TB / "tb_besm6_video_text_compact.sv"
        image = tmp_path / "video_text_compact.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012",
                "-s", "tb_besm6_video_text_compact",
                "-I", str(RTL), "-o", str(image),
                str(PKG), str(FONT), str(VIDEO), str(compact_tb),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=180,
        )
        assert build.returncode == 0, build.stdout + build.stderr

        run = subprocess.run(
            [str(vvp), str(image)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_VIDEO_TEXT_COMPACT DONE" in out, out[-4000:]

        fb = _parse_fb(out)

        # Shared ACPU/TERM page.
        assert fb[("ACPU", 2)].startswith("AB")
        assert fb[("ACPU", 3)].startswith("VG")
        assert fb[("SWITCH_CLEAR", 2)].strip() == ""
        assert fb[("TERM", 2)].startswith("Hello")
        assert fb[("PRESERVE", 2)].startswith("Hello")

        # 24-row depth, circular scroll, bottom rows unused.
        assert fb[("SCROLL", 2)].startswith("B")
        assert fb[("SCROLL", 3)].startswith("C")
        assert fb[("SCROLL_TAIL", 25)].startswith("Z")
        for row in (26, 27, 28, 29):
            assert fb[("SCROLL_TAIL", row)].strip() == ""
        match = CSCROLL_STATE_RE.search(out)
        assert match, "missing compact scroll state"
        assert tuple(int(x) for x in match.groups()) == (1, 23, 1)

        # Status: grouped octal RET on row 0, CYC on row 1.
        status0 = fb[("STATUS", 0)]
        status1 = fb[("STATUS", 1)]
        assert "BESM-6" in status0
        assert re.search(r"UP \d\d:\d\d:\d\d", status0)
        assert "RET 0 104 421 464 212 531 473 610" in status0
        assert "CPI(h)" in status0
        assert "CORE PIPE" in status1
        assert "SD OK" in status1
        assert "FAT NO" in status1
        assert "PAGE 0 ACPU" in status1
        assert "CYC 1 146 525 674 633 573 577 400" in status1

        # Debug page: one register per line, 80-column two-column fallback.
        assert fb[("DEBUG", 2)].startswith("BESM-6 DEBUG")
        assert "AUXILIARY" in fb[("DEBUG", 2)]
        assert "A 0 022 150 531 704 653" in fb[("DEBUG", 3)]
        assert "PC 11 064" in fb[("DEBUG", 3)]
        assert "Y 7 755 627 246 073 124" in fb[("DEBUG", 4)]
        assert "EA 00 000" in fb[("DEBUG", 4)]
        assert "R 101 010 = 52" in fb[("DEBUG", 5)]
        assert "STG 3" in fb[("DEBUG", 5)]
        assert "C 11 064 ACT 1" in fb[("DEBUG", 6)]
        assert "IRQ 05" in fb[("DEBUG", 6)]
        assert "K 00 012" in fb[("DEBUG", 7)]
        assert "MMU 1" in fb[("DEBUG", 7)]
        assert "H 00 365" in fb[("DEBUG", 8)]
        assert "M0   00 000" in fb[("DEBUG", 9)]
        assert "IR 0 443 212 636 115 274" in fb[("DEBUG", 9)]
        assert "M1   00 001" in fb[("DEBUG", 10)]
        assert "PTE 0 000 000 000 137 357" in fb[("DEBUG", 10)]
        assert "M3   00 003" in fb[("DEBUG", 12)]
        assert "RET 0 104 421 464 212 531 473 610" in fb[("DEBUG", 12)]
        assert "M4   00 004" in fb[("DEBUG", 13)]
        assert "CYC 1 146 525 674 633 573 577 400" in fb[("DEBUG", 13)]
        assert "M6   00 006" in fb[("DEBUG", 15)]
        assert "CPI(h)" in fb[("DEBUG", 15)]
        assert "M7   00 007" in fb[("DEBUG", 16)]
        assert "HALT 0" in fb[("DEBUG", 16)]
        assert "TRAP 1" in fb[("DEBUG", 16)]
        assert "PAGE 2 DBG" in fb[("DEBUG", 16)]
        assert "M10  00 012" in fb[("DEBUG", 19)]
        assert "M15  00 017" in fb[("DEBUG", 24)]
        assert "M0 = 0 (CONSTANT ZERO, NOT AN INDEX)" in fb[("DEBUG", 25)]
        assert "15-bit" in fb[("DEBUG", 26)]

        # Cursor.
        match = CCURSOR_RE.search(out)
        assert match, "missing compact cursor report"
        row, col, cell = int(match.group(1)), int(match.group(2)), int(match.group(3), 16)
        assert (row, col) == (0, 5)
        assert (cell >> 8) == 0x42
        assert fb[("CURSOR_ROW", 2)].startswith("XXXXX")
        assert (_parse_cells(out, "CURSOR_ROW", 2)[5] >> 8) & 0x40

        # Compact real-timing instance.
        match = CTIMING_H_RE.search(out)
        assert match and tuple(int(x) for x in match.groups()) == (800, 96)
        match = CTIMING_V_RE.search(out)
        assert match and int(match.group(1)) == 1600
        match = CTIMING_DE_RE.search(out)
        assert match and int(match.group(1)) == 307200
        match = CPIX_RE.search(out)
        assert match, "missing compact pixel report"
        nz, blank_nz, x_pixels = (int(x) for x in match.groups())
        assert nz > 0
        assert blank_nz == 0
        assert x_pixels == 0

        assert fb[("REAL", 2)].startswith("AB")
        assert fb[("REAL", 3)].startswith("VG")
