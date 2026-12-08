"""Tests for the WIDE128 (128x48, 5x10 cell) text-video mode.

The wide mode is a 1.5x smaller text grid at the unchanged 640x480 pixel
timing.  It has a 128-column АЦПУ page: a 128-character record fills exactly
one text row and is not folded at 80 columns.  The tests check the source
contract, the simulation transcript (full line, wrap, scroll, status, debug,
cursor), the actual 640-pixel line in the pixel stream, and module-level
synthesis of the core in both wide parameterisations.

These are simulation/mapping proofs only: no board, VGA PHY, monitor, fit or
timing closure is claimed.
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
FONT8 = RTL / "besm6_font8x16.sv"
FONT5 = RTL / "besm6_font5x10.sv"
VIDEO = RTL / "besm6_video_text.sv"
PKG = RTL / "besm6_video_pkg.sv"
TB_TOP = TB / "tb_besm6_video_text_wide.sv"
DOC = ROOT / "docs" / "video-text.md"

SOURCES = [PKG, FONT8, FONT5, VIDEO, TB_TOP]

DONE_RE = re.compile(r"TB_BESM6_VIDEO_TEXT_WIDE DONE errors=0")
STATE_RE = re.compile(r"WSTATE ROW=(\d+) COL=(\d+) WRAPPED=(\d)")
SCROLL_STATE_RE = re.compile(r"WSCROLL_STATE TOP=(\d+) ROW=(\d+) COL=(\d+)")
CURSOR_RE = re.compile(r"WCURSOR ROW=(\d+) COL=(\d+) CELL=([0-9a-fA-F]+)")
HPERIOD_RE = re.compile(r"WTIMING HPERIOD (\d+) HLOW (\d+)")
VLOW_RE = re.compile(r"WTIMING VLOW (\d+)")
DEPER_RE = re.compile(r"WTIMING DEPER (\d+)")
PIX_RE = re.compile(r"WPIX NONZERO (\d+) BLANK_NONZERO (\d+) X (\d+)")
LINE_RE = re.compile(r"WLINE CELLS (\d+) PIXELS (\d+)")
LINE_LIT_RE = re.compile(r"WLINE_LIT ([01]+)")
GLYPH_CODE_RE = re.compile(r"WGLYPH CODE ([0-9a-fA-F]+)")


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
    candidates.append(
        temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin" / "yosys.exe"
    )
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


def _parse_wfb(output: str) -> dict[tuple[str, int], str]:
    rows: dict[tuple[str, int], str] = {}
    for line in output.splitlines():
        parts = line.split(" ", 3)
        if len(parts) != 4 or parts[0] not in ("WFB", "WRFB"):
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


def _cells(output: str, tag: str, row: int) -> list[int]:
    for line in output.splitlines():
        parts = line.split(" ", 3)
        if len(parts) != 4 or parts[0] not in ("WFB", "WRFB"):
            continue
        if parts[1] != tag or parts[2] != str(row):
            continue
        body = parts[3].strip()
        return [int(body[i:i + 4], 16) for i in range(0, len(body), 4)]
    raise AssertionError(f"missing framebuffer row {tag} {row}")


def _final_stat_counts(output: str, top: str) -> dict[str, int]:
    headers = list(re.finditer(rf"^=== {re.escape(top)} ===$", output, re.MULTILINE))
    assert headers, f"no final stat block for {top}"
    block = output[headers[-1].end():]
    counts: dict[str, int] = {}
    for match in re.finditer(r"^\s*(\d+)\s+(\S+)\s*$", block, re.MULTILINE):
        counts[match.group(2)] = int(match.group(1))
    return counts


def _lut_total(counts: dict[str, int]) -> int:
    return sum(counts.get(f"LUT{i}", 0) for i in range(1, 5))


def _bsram_blocks(counts: dict[str, int]) -> int:
    # The packed 12-bit framebuffer maps to DPB (or DPX9B); the 18-bit page
    # rings stay DPX9B.  Every listed primitive occupies one BSRAM site.
    return sum(counts.get(name, 0) for name in ("DPB", "DPX9", "DPX9B",
                                                "SDPX9B", "SPX9", "SP"))


def _run_wide_synth(tmp_path: Path, compact: int) -> tuple[dict[str, int], str]:
    yosys = _find_yosys()
    if yosys is None:
        pytest.skip("Yosys not found; set YOSYS_BIN or install OSS CAD Suite")
    script = "\n".join(
        [
            "read_slang -j 1 --unroll-limit 16000 --single-unit --no-proc "
            "-I sv/rtl "
            "sv/rtl/video/besm6_video_pkg.sv sv/rtl/video/besm6_font8x16.sv "
            "sv/rtl/video/besm6_font5x10.sv sv/rtl/video/besm6_video_text.sv "
            f"--top besm6_video_text -G WIDE128=1 -G COMPACT_PAGES={compact}",
            "synth_gowin -family gw5a -top besm6_video_text -noiopads",
            "stat",
            "",
        ]
    )
    script_path = tmp_path / f"video_text_wide_{compact}.ys"
    script_path.write_text(script, encoding="ascii")
    result = subprocess.run(
        [str(yosys), "-Q", "-m", "slang", "-s", str(script_path)],
        cwd=ROOT,
        env=_yosys_env(yosys),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=900,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output[-4000:]
    return _final_stat_counts(output, "besm6_video_text"), output


def video_text() -> str:
    text = (RTL / "besm6_video_text.sv").read_text(encoding="utf-8")
    return text + "\n" + "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((RTL / "video").glob("*.svh"))
    )


class TestWideSource:
    def test_deliverables_exist(self) -> None:
        for path in (*SOURCES, DOC):
            assert path.is_file(), f"missing {path}"

    def test_include_guards(self) -> None:
        for path in (PKG, FONT5, VIDEO, TB_TOP):
            text = path.read_text(encoding="utf-8")
            guard = re.search(r"`ifndef\s+(\w+)", text)
            assert guard, f"{path.name}: no include guard"
            assert f"`define {guard.group(1)}" in text
            assert f"`endif  // {guard.group(1)}" in text

    def test_font5x10_is_local_and_5x10(self) -> None:
        text = FONT5.read_text(encoding="utf-8")
        assert "authored for this project" in text
        assert "module besm6_font5x10" in text
        assert "input  logic [3:0] row" in text
        assert "output logic [7:0] bitmap" in text
        assert "8'h41: glyph5x7" in text  # 'A'
        # Rows 1..7 carry the glyph; row 0 and 8..9 are the 3-row gap.
        assert "row >= 4'd1 && row <= 4'd7" in text

    def test_geometry_parameters(self) -> None:
        text = video_text()
        assert "parameter bit WIDE128 = 1'b0" in text
        assert "localparam int CELL_W = WIDE128 ? 5 : 8;" in text
        assert "localparam int CELL_H = WIDE128 ? 10 : 16;" in text
        assert "localparam int FB_COLS = WIDE128 ? 128 : 80;" in text
        assert "localparam int FB_ROWS = WIDE128 ? 48 : 30;" in text
        # Wrappers pass the mode through without changing the 60B default.
        ui = (RTL / "besm6_tang_video_ui.sv").read_text(encoding="utf-8")
        assert "parameter bit WIDE128       = 1'b0" in ui
        assert ".WIDE128      (WIDE128)" in ui
        video = (RTL / "besm6_tang_vga_video.sv").read_text(encoding="utf-8")
        assert "parameter bit WIDE128       = 1'b0" in video
        assert ".WIDE128      (WIDE128)" in video
        board = (RTL / "besm6_tang_vga_board.sv").read_text(encoding="utf-8")
        assert "parameter bit          VIDEO_WIDE128         = 1'b0" in board
        assert ".VIDEO_WIDE128        (VIDEO_WIDE128)" in board

    def test_filelists_carry_font5x10(self) -> None:
        for name in ("besm6_tang_vga_video.f", "besm6_tang_vga.f"):
            text = (ROOT / "fpga" / "common" / name).read_text(encoding="utf-8")
            assert "sv/rtl/video/besm6_font5x10.sv" in text, name


class TestWideSimulation:
    def test_simulation(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "video_text_wide.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_video_text_wide",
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
            timeout=900,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out[-4000:]
        assert DONE_RE.search(out), out[-4000:]

        fb = _parse_wfb(out)

        # 1. A 128-character ACPU record fills exactly one row of 128 cells.
        expected = "0123456789" * 12 + "01234567"
        assert len(expected) == 128
        assert fb[("ACPU128", 2)] == expected
        # No 80-column fold: row 3 is blank before the next record.
        assert fb[("ACPU128", 3)].strip() == ""
        match = STATE_RE.search(out)
        assert match, "missing ACPU state"
        assert tuple(int(x) for x in match.groups()) == (1, 0, 0)

        # 2. The next record starts on row 3 (text row 1), not after a
        #    spurious blank line caused by the exact-fill wrap.
        assert fb[("ACPU_NEXT", 3)].startswith("A")
        assert fb[("ACPU_NEXT", 3)][1:].strip() == ""
        assert fb[("ACPU_NEXT", 2)] == expected

        # 3. TERM wraps at 128 columns, not 80.
        assert fb[("TERM_WRAP", 2)] == "X" * 128
        assert fb[("TERM_WRAP", 3)].startswith("Y")
        assert fb[("TERM_WRAP", 3)][1:].strip() == ""

        # 4. 46-row circular scroll.
        assert fb[("SCROLL", 2)].startswith("B")
        assert fb[("SCROLL", 3)].startswith("C")
        assert fb[("SCROLL_LAST", 47)].startswith("Z")
        match = SCROLL_STATE_RE.search(out)
        assert match, "missing wide scroll state"
        assert tuple(int(x) for x in match.groups()) == (1, 45, 1)

        # 5. Status and debug text.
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

        assert fb[("DEBUG", 2)].startswith("BESM-6 DEBUG")
        assert "A 0 022 150 531 704 653" in fb[("DEBUG", 3)]
        assert "Y 7 755 627 246 073 124" in fb[("DEBUG", 4)]
        assert "R 101 010 = 52" in fb[("DEBUG", 5)]
        assert "C 11 064 ACT 1" in fb[("DEBUG", 6)]
        assert "K 00 012" in fb[("DEBUG", 7)]
        assert "H 00 365" in fb[("DEBUG", 8)]
        assert "M0   00 000" in fb[("DEBUG", 9)]
        assert "M1   00 001" in fb[("DEBUG", 10)]
        assert "M2   00 002" in fb[("DEBUG", 11)]
        assert "M3   00 003" in fb[("DEBUG", 12)]
        assert "M4   00 004" in fb[("DEBUG", 13)]
        assert "M5   00 005" in fb[("DEBUG", 14)]
        assert "M6   00 006" in fb[("DEBUG", 15)]
        assert "M7   00 007" in fb[("DEBUG", 16)]
        assert "M8   00 010" in fb[("DEBUG", 17)]
        assert "M9   00 011" in fb[("DEBUG", 18)]
        assert "M10  00 012" in fb[("DEBUG", 19)]
        assert "M11  00 013" in fb[("DEBUG", 20)]
        assert "M12  00 014" in fb[("DEBUG", 21)]
        assert "M13  00 015" in fb[("DEBUG", 22)]
        assert "M14  00 016" in fb[("DEBUG", 23)]
        assert "M15  00 017" in fb[("DEBUG", 24)]
        assert "AUXILIARY" in fb[("DEBUG", 25)]
        assert "PC 11 064" in fb[("DEBUG", 26)]
        assert "EA 00 000" in fb[("DEBUG", 27)]
        assert "STG 3" in fb[("DEBUG", 28)]
        assert "IRQ 05" in fb[("DEBUG", 29)]
        assert "MMU 1" in fb[("DEBUG", 30)]
        assert "IR 0 443 212 636 115 274" in fb[("DEBUG", 31)]
        assert "PTE 0 000 000 000 137 357" in fb[("DEBUG", 32)]
        assert "RET 0 104 421 464 212 531 473 610" in fb[("DEBUG", 33)]
        assert "CYC 1 146 525 674 633 573 577 400" in fb[("DEBUG", 34)]
        assert "CPI(h)" in fb[("DEBUG", 35)]
        assert "CORE PIPE" in fb[("DEBUG", 35)]
        assert "SD OK" in fb[("DEBUG", 35)]
        assert "FAT NO" in fb[("DEBUG", 35)]
        assert "HALT 0" in fb[("DEBUG", 36)]
        assert "TRAP 1" in fb[("DEBUG", 36)]
        assert "PAGE 2 DBG" in fb[("DEBUG", 36)]
        assert "NORM ROUND LOG MUL ADD OVFL" in fb[("DEBUG", 37)]
        assert "C = 15-bit change register; ACT = apply flag" in fb[("DEBUG", 38)]
        assert "M0 = 0 (CONSTANT ZERO, NOT AN INDEX)" in fb[("DEBUG", 39)]

        # 6. Cursor remains a reverse-video cell at (row 0, col 5).
        match = CURSOR_RE.search(out)
        assert match, "missing wide cursor report"
        row, col, cell = int(match.group(1)), int(match.group(2)), int(match.group(3), 16)
        assert (row, col) == (0, 5)
        assert (cell >> 8) == 0x42
        assert fb[("CURSOR_ROW", 2)].startswith("XXXXX")
        assert (_cells(out, "CURSOR_ROW", 2)[5] >> 8) & 0x40

        # 7. Real 640x480 timing and the actual pixel line.
        match = HPERIOD_RE.search(out)
        assert match, "missing wide H timing"
        assert tuple(int(x) for x in match.groups()) == (800, 96)
        match = VLOW_RE.search(out)
        assert match and int(match.group(1)) == 1600
        match = DEPER_RE.search(out)
        assert match and int(match.group(1)) == 307200
        match = PIX_RE.search(out)
        assert match, "missing wide pixel report"
        nz, blank_nz, x_pixels = (int(x) for x in match.groups())
        assert nz > 0
        assert blank_nz == 0
        assert x_pixels == 0

        # The real-timing framebuffer carries the same 128-character line.
        assert fb[("REAL128", 2)] == expected
        assert fb[("REAL128", 3)].strip() == ""

        # Every one of the 128 cells of the first text row has lit pixels:
        # the line spans 640 pixels and the 128th cell (x=635..639) is drawn.
        match = LINE_RE.search(out)
        assert match, "missing line occupancy"
        assert int(match.group(1)) == 128
        assert int(match.group(2)) > 0
        match = LINE_LIT_RE.search(out)
        assert match, "missing per-cell line occupancy"
        assert match.group(1) == "1" * 128
        assert "WLINE_LAST_CELL_LIT 1" in out

        # The 5x10 glyph capture: rows 1..7 carry the glyph, rows 0/8/9 blank.
        assert GLYPH_CODE_RE.search(out)
        glyph_rows = re.findall(r"WGLYPH\|([01]{5})", out)
        assert len(glyph_rows) == 10
        assert glyph_rows[0] == "00000"
        assert glyph_rows[8] == "00000"
        assert glyph_rows[9] == "00000"
        assert any(row != "00000" for row in glyph_rows[1:8])


class TestWideIntegration:
    def test_wide_vga_wrapper_elaborates(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, _vvp = sim
        image = tmp_path / "vga_wide_elab.vvp"
        result = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "besm6_tang_vga_video",
                "-I", str(RTL), "-o", str(image),
                "-f", "fpga/common/besm6_tang_vga_video.f",
                "-P", "besm6_tang_vga_video.WIDE128=1",
                "-P", "besm6_tang_vga_video.COMPACT_PAGES=0",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
        )
        out = result.stdout + result.stderr
        assert result.returncode == 0, out[-4000:]
        assert image.is_file()


class TestWideSynthesis:
    def test_wide_full_core_maps(self, tmp_path: Path) -> None:
        counts, _ = _run_wide_synth(tmp_path, compact=0)
        blocks = _bsram_blocks(counts)
        lut = _lut_total(counts)
        # Measured baseline on the current merged core.  This is a mapping
        # regression guard, not a fit claim; update it with any memory-layout
        # change and re-run the full profile build.
        assert 28 <= blocks <= 35, (blocks, counts)
        assert 8500 <= lut <= 15000, (lut, counts)

    def test_wide_compact_core_maps(self, tmp_path: Path) -> None:
        counts, _ = _run_wide_synth(tmp_path, compact=1)
        blocks = _bsram_blocks(counts)
        lut = _lut_total(counts)
        # Measured baseline on the current compact core (same caveat as the
        # full build above).  This is a 138K single-page variant, not the
        # 5-BSRAM 60B profile.
        # 2026-12-08: the narrow formatter arithmetic (number/status functions)
        # cut this from >=6500 to 6148, so the guard tracks the lower mapping.
        assert 13 <= blocks <= 19, (blocks, counts)
        assert 5500 <= lut <= 12000, (lut, counts)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
