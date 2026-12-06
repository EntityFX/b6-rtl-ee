"""Directed long-output and scrollback test for the ACPU page.

The bench feeds 200 records into a 2-page retained ring, then exercises
PgUp/PgDn/Home/End while new output arrives.  Both the 128x48 ring (92 rows)
and the 80x30 full ring (56 rows) are checked; compact mode retains no
off-screen history.

Icarus simulation only; no board or hardware capture is implied.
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
FONT8 = RTL / "besm6_font8x16.sv"
FONT5 = RTL / "besm6_font5x10.sv"
VIDEO = RTL / "besm6_video_text.sv"
TB_TOP = TB / "tb_besm6_video_text_scroll.sv"

DONE_RE = re.compile(r"TB_BESM6_VIDEO_TEXT_SCROLL DONE errors=0")
GEOM_RE = re.compile(
    r"LONGGEOM WIDE=(\d) COLS=(\d+) DEPTH=(\d+) VIEWMAX=(\d+) PAGE=(\d+) STEP=(\d+)"
)
STATE_RE = re.compile(
    r"LONGSTATE (\w+) TOP=(\d+) VIEW=(\d+) HIST=(\d+) ROW=(\d+) COL=(\d+)"
)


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


def _run_scroll(tmp_path: Path, variant: str) -> tuple[str, dict, dict]:
    sim = _find_iverilog()
    if sim is None:
        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, vvp = sim
    image = tmp_path / f"video_text_scroll_{variant}.vvp"
    define = ["-DTB_SCROLL_80"] if variant == "80" else []
    build = subprocess.run(
        [
            str(iverilog), "-g2012", *define,
            "-s", "tb_besm6_video_text_scroll",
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

    rows: dict[tuple[str, int], str] = {}
    for line in out.splitlines():
        parts = line.split(" ", 3)
        if len(parts) != 4 or parts[0] != "LONGFB":
            continue
        rows[(parts[1], int(parts[2]))] = _decode_row(parts[3])
    states = {
        m.group(1): tuple(int(x) for x in m.groups()[1:])
        for m in STATE_RE.finditer(out)
    }
    return out, rows, states


EXPECT = {
    "128": {
        "geom": (1, 128, 92, 46, 46, 23),
        "firsts": {
            "NEWEST": 154, "PGUP1": 131, "PGDN": 154, "FREEZE": 131,
            "HOME": 109, "MORE": 119, "END": 165,
        },
        "states": {
            "NEWEST": (62, 0, 46), "PGUP1": (62, 23, 46),
            "PGDN": (62, 0, 46), "FREEZE": (63, 24, 46),
            "HOME": (63, 46, 46), "MORE": (73, 46, 46),
            "END": (73, 0, 46),
        },
    },
    "80": {
        "geom": (0, 80, 56, 28, 28, 14),
        "firsts": {
            "NEWEST": 172, "PGUP1": 158, "PGDN": 172, "FREEZE": 158,
            "HOME": 145, "MORE": 155, "END": 183,
        },
        "states": {
            "NEWEST": (4, 0, 28), "PGUP1": (4, 14, 28),
            "PGDN": (4, 0, 28), "FREEZE": (5, 15, 28),
            "HOME": (5, 28, 28), "MORE": (15, 28, 28),
            "END": (15, 0, 28),
        },
    },
}


@pytest.mark.parametrize("variant", ["128", "80"])
def test_long_output_scrollback(tmp_path: Path, variant: str) -> None:
    out, rows, states = _run_scroll(tmp_path, variant)
    exp = EXPECT[variant]

    geom = GEOM_RE.search(out)
    assert geom, "missing LONGGEOM"
    assert tuple(int(x) for x in geom.groups()) == exp["geom"]

    for tag, first_record in exp["firsts"].items():
        for offset, row in enumerate(range(2, 2 + exp["geom"][4])):
            expected = f"MONSYS LINE {first_record + offset:03d}"
            assert rows[(tag, row)].startswith(expected), (
                tag, row, rows[(tag, row)], expected
            )

    for tag, (top, view, hist) in exp["states"].items():
        assert states[tag][0] == top, (tag, states[tag])
        assert states[tag][1] == view, (tag, states[tag])
        assert states[tag][2] == hist, (tag, states[tag])

    # PgUp while new output arrives must not move the visible records.
    page_rows = exp["geom"][4]
    for row in range(2, 2 + page_rows):
        assert rows[("FREEZE", row)] == rows[("PGUP1", row)]
        assert rows[("PGDN", row)] == rows[("NEWEST", row)]

    # Feeding 10 more records at Home rolls the oldest rows off.
    assert rows[("MORE", 2)] != rows[("HOME", 2)]
    assert not rows[("MORE", 2)].startswith(
        f"MONSYS LINE {exp['firsts']['HOME']:03d}"
    )

    # End returns to the newest window.
    assert rows[("END", 2 + page_rows - 1)].startswith("MONSYS LINE 210")
