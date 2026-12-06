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
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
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


def find_yosys() -> Path | None:
    candidates: list[Path] = []
    env_bin = os.environ.get("YOSYS_BIN")
    if env_bin:
        path = Path(env_bin)
        candidates.append(path / "yosys.exe" if path.is_dir() else path)
    which = shutil.which("yosys")
    if which:
        candidates.append(Path(which))
    temp = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".")
    candidates.append(temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin" /
                      ("yosys.exe" if os.name == "nt" else "yosys"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def test_rtc_survives_gowin_dff_legalization(tmp_path: Path) -> None:
    """The calendar must not reset to a non-zero asynchronous value.

    The full 138K recipe legalizes FFs for the Gowin primitives; a BCD
    DATE_INIT used as an async reset value aborts that pass.  Keep the
    buildable contract pinned to a small block-level run instead of a full
    SoC synthesis.
    """
    yosys = find_yosys()
    if yosys is None:
        pytest.skip("Yosys not found; set YOSYS_BIN or install OSS CAD Suite")
    script = tmp_path / "rtc_dff.ys"
    script.write_text(
        "\n".join([
            "read_verilog -sv sv/rtl/soc/besm6_rtc.sv",
            "hierarchy -top besm6_rtc",
            "proc",
            "opt",
            "techmap",
            "opt",
            "dfflegalize -cell $_DFF_?_ 0 -cell $_DFFE_?P_ 0 "
            "-cell $_SDFFE_?P?P_ r -cell $_DFFE_?P?P_ r "
            "-cell $_DLATCH_?_ x -cell $_DLATCH_?P?_ x",
            "check -noinit",
            "",
        ]),
        encoding="ascii",
    )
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
    result = subprocess.run(
        [str(yosys), "-Q", "-s", str(script)], cwd=ROOT, env=env,
        capture_output=True, text=True, errors="replace", timeout=120,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out[-4000:]
    assert "cannot be legalized" not in out, out[-4000:]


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
