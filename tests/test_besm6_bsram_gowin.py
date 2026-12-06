"""Measured Gowin GW5A mapping for ``besm6_mem_bsram``.

These tests are deliberately synthesis mapping checks, not fit or timing
sign-off.  They run ``synth_gowin -family gw5a -top besm6_mem_bsram -noiopads``
on the real RTL with two parameter sets:

* 1024 x 48 -- the canonical small array, expected to map to 3 x SPX9;
* 32768 x 48 -- the 32K main-memory profile, expected to map to 96 SP blocks.

The 32K case scales the measured 3-block/1024-word ratio by 32; it is included
as a normal test because it synthesizes in a few seconds on the development
host.  If Yosys is not installed the tests skip cleanly.  The result is mapped
block-RAM inference only; it says nothing about placement, routing or fmax.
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
BSRAM = ROOT / "sv" / "rtl" / "soc" / "besm6_mem_bsram.sv"
TOP = "besm6_mem_bsram"

SMALL_TIMEOUT_S = 180
LARGE_TIMEOUT_S = 300

_CELL_RE = re.compile(r"^\s*(\d+)\s+(SPX9|SP)\s*$", re.MULTILINE)


def _yosys_candidates() -> list[Path]:
    candidates: list[Path] = []
    env_bin = os.environ.get("YOSYS_BIN")
    if env_bin:
        path = Path(env_bin)
        if path.is_dir():
            candidates.append(path / "yosys.exe")
            candidates.append(path / "bin" / "yosys.exe")
        else:
            candidates.append(path)

    temp = Path(os.environ.get("TEMP") or tempfile.gettempdir())
    candidates.append(
        temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin" / "yosys.exe"
    )

    found = shutil.which("yosys")
    if found:
        candidates.append(Path(found))

    toolchain = Path("C:/tools/b6-toolchain")
    candidates.append(toolchain / "bin" / "yosys.exe")
    candidates.append(toolchain / "yosys.exe")
    if toolchain.is_dir():
        discovered = next(toolchain.rglob("yosys.exe"), None)
        if discovered is not None:
            candidates.append(discovered)

    return candidates


def _find_yosys() -> Path | None:
    for candidate in _yosys_candidates():
        if candidate.is_file():
            return candidate
    return None


def _yosys_env(yosys: Path) -> dict[str, str]:
    """Make an OSS CAD Suite ``bin/yosys.exe`` find its sibling DLLs."""
    env = os.environ.copy()
    parts = [str(yosys.parent)]
    suite_lib = yosys.parent.parent / "lib"
    if suite_lib.is_dir():
        parts.append(str(suite_lib))
    old_path = env.get("PATH")
    if old_path:
        parts.append(old_path)
    env["PATH"] = os.pathsep.join(parts)
    return env


@pytest.fixture(scope="session")
def yosys() -> Path:
    exe = _find_yosys()
    if exe is None:
        pytest.skip(
            "Yosys not found; looked at YOSYS_BIN, %TEMP%/opencode/oss-cad, "
            "PATH and C:/tools/b6-toolchain"
        )
    return exe


def _parse_stat_counts(output: str) -> dict[str, int]:
    """Return SP/SPX9 counts from the final top-level ``stat`` block."""
    headers = list(re.finditer(rf"^=== {re.escape(TOP)} ===$", output, re.MULTILINE))
    assert headers, "no top-level stat block for besm6_mem_bsram in Yosys output"
    # The final block is the top module's local count after synthesis.
    block = output[headers[-1].end():]
    counts: dict[str, int] = {}
    for match in _CELL_RE.finditer(block):
        count = int(match.group(1))
        name = match.group(2)
        counts[name] = max(counts.get(name, 0), count)
    return counts


def _synthesize(
    yosys: Path,
    tmp_path: Path,
    words: int,
    addr_w: int,
    timeout_s: int,
) -> tuple[dict[str, int], str]:
    script = "\n".join(
        (
            f'read_verilog -sv "{BSRAM.as_posix()}"',
            f"chparam -set WORDS {words} -set ADDR_W {addr_w} {TOP}",
            f"synth_gowin -family gw5a -top {TOP} -noiopads",
            "stat",
            "",
        )
    )
    script_path = tmp_path / f"{TOP}_{words}x48.ys"
    script_path.write_text(script, encoding="utf-8")

    try:
        result = subprocess.run(
            [str(yosys), "-s", str(script_path)],
            cwd=str(ROOT),
            env=_yosys_env(yosys),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        pytest.fail(
            f"{words}x48 synthesis exceeded {timeout_s}s; "
            f"tail:\n{(stdout + stderr)[-4000:]}"
        )

    output = result.stdout + result.stderr
    if result.returncode != 0:
        pytest.fail(
            f"Yosys failed for {words}x48 with exit {result.returncode}; "
            f"tail:\n{output[-4000:]}"
        )
    return _parse_stat_counts(output), output


def test_1024x48_maps_to_three_spx9(tmp_path: Path, yosys: Path) -> None:
    counts, _output = _synthesize(
        yosys, tmp_path, words=1024, addr_w=10, timeout_s=SMALL_TIMEOUT_S
    )
    spx9 = counts.get("SPX9", 0)
    sp = counts.get("SP", 0)
    assert (spx9, sp) == (3, 0), (
        "expected a 1024x48 array to map to 3 SPX9 and no SP blocks; "
        f"got SPX9={spx9}, SP={sp} (all BSRAM counts: {counts})"
    )


def test_32768x48_maps_to_96_sp_blocks(tmp_path: Path, yosys: Path) -> None:
    counts, _output = _synthesize(
        yosys, tmp_path, words=32768, addr_w=15, timeout_s=LARGE_TIMEOUT_S
    )
    spx9 = counts.get("SPX9", 0)
    sp = counts.get("SP", 0)
    assert spx9 + sp == 96, (
        "expected a 32768x48 array to map to 96 SP/SPX9 blocks "
        f"(32 x the measured 1024x48 ratio); got SPX9={spx9}, SP={sp} "
        f"(all BSRAM counts: {counts})"
    )
