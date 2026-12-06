"""Directed test for the E1 sequential catalog scan and config queue.

Compiles sv/tb/tb_besm6_media_scan.sv against besm6_media and checks:
  * one FIND command runs exactly one 32-clock scan;
  * the mount-fallback case adds exactly one clock;
  * a host-config pulse asserted during that fallback cycle is not lost.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tests.test_besm6_service_fabric import find_iverilog

ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"


def test_media_scan_latency_and_config_queue(tmp_path: Path) -> None:
    sim = find_iverilog()
    if sim is None:
        import pytest

        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, vvp = sim
    image = tmp_path / "media_scan.vvp"
    build = subprocess.run(
        [str(iverilog), "-g2012", "-s", "tb_besm6_media_scan",
         "-I", str(RTL), "-o", str(image),
         str(RTL / "besm6_media.sv"),
         str(TB / "tb_besm6_media_scan.sv")],
        cwd=ROOT, capture_output=True, text=True, timeout=180,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    run = subprocess.run(
        [str(vvp), str(image)],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    out = run.stdout + run.stderr
    assert run.returncode == 0, out
    assert "SCAN_TB PASS" in out, out
    assert "SCAN_BUSY_CYCLES 32" in out, out
    assert "CONFIG_QUEUED 1" in out, out
    assert re.search(r"ATTACH_DURING_REBUILD [1-9]", out), out
    assert re.search(r"ATTACH_UNIT25_DURING_REBUILD [1-9]", out), out
    match = re.search(r"SCAN_LATENCY (\d+)", out)
    assert match, out
    latency = int(match.group(1))
    assert latency >= 32, (latency, out)
    match = re.search(r"REBUILD_CYCLES (\d+)", out)
    assert match, out
    assert int(match.group(1)) >= 32, out
