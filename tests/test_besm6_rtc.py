"""Directed tests for the BESM-6 time-of-day / calendar clock (besm6_rtc).

The clock is the source for E50 067 DATE* and CTIME/STIME.  These tests cover
the initial BCD word, the 10 Hz decisecond carry, a normal day rollover, a
leap-year 29 February, and a non-leap 1 March.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"


def find_iverilog() -> tuple[Path, Path] | None:
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    temp = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".")
    candidates.extend([
        temp / "iverilog-portable" / "app" / "bin",
        ROOT / "tools" / "iverilog" / "bin",
    ])
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def test_rtc_directed(tmp_path: Path) -> None:
    sim = find_iverilog()
    if sim is None:
        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, vvp = sim
    image = tmp_path / "rtc.vvp"
    build = subprocess.run(
        [str(iverilog), "-g2012", "-I", str(RTL), "-s", "tb_besm6_rtc",
         "-o", str(image), str(RTL / "besm6_rtc.sv"), str(TB / "tb_besm6_rtc.sv")],
        cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=120,
    )
    assert build.returncode == 0, build.stdout + build.stderr

    run = subprocess.run(
        [str(vvp), str(image)], cwd=ROOT, capture_output=True,
        text=True, errors="replace", timeout=120,
    )
    out = run.stdout + run.stderr
    assert run.returncode == 0, out
    assert "RTC_TB PASS" in out, out[-4000:]
    assert "RTC_TB FAIL" not in out, out[-4000:]
