"""Tests for the Gowin DDR3 48-bit-word adapter and its app-interface model.

The adapter is simulated against a behavioral model of the Gowin DDR3 Memory
Interface user interface.  The vendor IP itself is encrypted and is not used
by this test.  The directed bench covers init calibration, four-word beat
boundaries, cache hits/misses, byte masks/padding, 17-bit addresses,
backpressure, and a 64K out-of-range guard.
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
DOC = ROOT / "docs" / "ddr3-integration.md"

BRIDGE = RTL / "besm6_gowin_ddr3_word_bridge.sv"
MODEL = TB / "besm6_ddr3_app_model.sv"
TBENCH = TB / "tb_besm6_gowin_ddr3_bridge.sv"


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
        Path("C:/tools/b6-toolchain/iverilog-portable/app/bin"),
        temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class TestDdr3BridgeSource:
    def test_deliverables_exist(self) -> None:
        for path in (BRIDGE, MODEL, TBENCH, DOC):
            assert path.is_file(), f"missing {path}"

    def test_adapter_address_map_and_protocol(self) -> None:
        text = BRIDGE.read_text(encoding="utf-8")
        for token in (
            "module besm6_gowin_ddr3_word_adapter",
            "parameter logic [28:0] BASE_ADDR",
            "BASE_ADDR + (req_beat_ext << 3)",
            "app_cmd    = 3'b001;",
            "app_cmd         = 3'b000;",
            "app_wr_data_mask",
            "req_lane_mask[5:0]",
            "req_lane_mask[13:8]",
            "req_lane_mask[21:16]",
            "req_lane_mask[29:24]",
            "cache_valid_q",
            "cache_tag_q",
            "S_RD_WAIT",
            "S_DONE",
            "MODEL_READ_LATENCY",
            "BESM6_GOWIN_DDR3",
        ):
            assert token in text, f"missing bridge token {token!r}"

    def test_default_is_fail_closed(self) -> None:
        text = BRIDGE.read_text(encoding="utf-8")
        assert "assign ready_o = 1'b0;" in text
        assert "assign error_o = req_i;" in text
        # The functional body must be behind the explicit simulation define.
        assert "`ifdef BESM6_GOWIN_DDR3" in text
        assert "`else" in text

    def test_model_is_simulation_only(self) -> None:
        text = MODEL.read_text(encoding="utf-8")
        for token in (
            "module besm6_ddr3_app_model",
            "SIMULATION-ONLY",
            "wr_data_mask",
            "!wr_data_mask[b]",
            "init_calib_complete",
            "READ_LATENCY",
            "BP",
        ):
            assert token in text, f"missing model token {token!r}"
        assert "DDR3 controller" in text or "not a DDR3 controller" in text.lower()


class TestDdr3BridgeSimulation:
    def test_adapter_against_behavioral_model(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim

        image = tmp_path / "ddr3_bridge.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-DBESM6_GOWIN_DDR3",
                "-s", "tb_besm6_gowin_ddr3_bridge",
                "-o", str(image),
                str(TBENCH), str(BRIDGE), str(MODEL),
            ],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=180,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        assert "warning:" not in build.stderr.lower(), build.stderr

        run = subprocess.run(
            [str(vvp), str(image)],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=300,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_GOWIN_DDR3_BRIDGE PASS" in out, out[-4000:]

        match = re.search(
            r"cmd_stalls=(\d+) data_stalls=(\d+) read_hits=(\d+) "
            r"read_misses=(\d+) min_miss=(\d+) max_hit=(\d+)",
            out,
        )
        assert match, out[-2000:]
        cmd_stalls, data_stalls, read_hits, read_misses, min_miss, max_hit = (
            int(value) for value in match.groups()
        )
        assert cmd_stalls > 0, "command backpressure was not exercised"
        assert data_stalls > 0, "write-data backpressure was not exercised"
        assert read_hits > 0 and read_misses > 0
        assert max_hit == 1, "cache hit should complete in one cycle"
        assert min_miss >= 2, "cache miss should take longer than a hit"
