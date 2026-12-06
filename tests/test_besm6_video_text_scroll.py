"""Directed long-output scroll test for the 128x48 ACPU page.

``tb_besm6_video_text_scroll`` feeds 60 full records into the 46-row circular
АЦПУ ring.  This test proves that the newest 46 records remain visible, that
the 14 oldest records have rolled off, and that the ring state is exactly
46 rows deep.  It is an Icarus simulation only; no board or hardware capture
is implied.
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
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
PKG = RTL / "besm6_video_pkg.sv"
FONT8 = RTL / "besm6_font8x16.sv"
FONT5 = RTL / "besm6_font5x10.sv"
VIDEO = RTL / "besm6_video_text.sv"
TB_TOP = TB / "tb_besm6_video_text_scroll.sv"

DONE_RE = re.compile(r"TB_BESM6_VIDEO_TEXT_SCROLL DONE errors=0")
STATE_RE = re.compile(r"LONGSTATE TOP=(\d+) ROW=(\d+) COL=(\d+) WRAPPED=(\d)")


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


def _decode_row(body: str) -> str:
    body = body.strip()
    chars = []
    for i in range(0, len(body), 4):
        value = int(body[i + 2:i + 4], 16)
        chars.append(chr(value) if 32 <= value < 127 else ".")
    return "".join(chars)


def test_long_output_scroll(tmp_path: Path) -> None:
    sim = _find_iverilog()
    if sim is None:
        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, vvp = sim
    image = tmp_path / "video_text_scroll.vvp"
    build = subprocess.run(
        [
            str(iverilog), "-g2012", "-s", "tb_besm6_video_text_scroll",
            "-I", str(RTL), "-o", str(image),
            str(PKG), str(FONT8), str(FONT5), str(VIDEO), str(TB_TOP),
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
    assert DONE_RE.search(out), out[-4000:]

    rows: dict[int, str] = {}
    for line in out.splitlines():
        parts = line.split(" ", 3)
        if len(parts) != 4 or parts[0] != "LONGFB":
            continue
        rows[int(parts[2])] = _decode_row(parts[3])

    # The visible page is framebuffer rows 2..47 (46 text rows).  The bench
    # sends end-of-record between records but not after the last one, so the
    # last 46 records (14..59) are still on the page: the oldest 14 rolled off.
    assert len(rows) == 46
    for offset, framebuffer_row in enumerate(range(2, 48)):
        expected = f"MONSYS LINE {14 + offset:02d}"
        assert rows[framebuffer_row].startswith(expected), (
            framebuffer_row, rows[framebuffer_row], expected
        )
    assert "MONSYS LINE 13" not in rows[2]
    assert "MONSYS LINE 12" not in "".join(rows.values())[:128]

    match = STATE_RE.search(out)
    assert match, "missing LONGSTATE"
    top, row, col, wrapped = (int(x) for x in match.groups())
    assert (top, row, col, wrapped) == (14, 45, 14, 0)

    # The retained-history depth is exactly the visible page: 46 rows.  There
    # is no hidden ring bank, so PgUp/PgDn cannot reveal older records.
    assert "LONGTOP_LINE" in out
    assert "LONGBOTTOM_LINE" in out
