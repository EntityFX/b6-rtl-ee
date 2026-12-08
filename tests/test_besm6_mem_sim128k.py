"""Tests for besm6_mem_sim128k, the simulation-only 128K x 48 backend.

The directed testbench writes and reads the four boundary addresses (0, 65535,
65536, 131071), checks the exact one-cycle latency, active-high byte enables,
$readmemh preload and the out-of-range guard on a 64K instance.  This module
also drives the full-array $writememh dump, which the test cross-checks against
the same expected image.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
DOC = ROOT / "docs" / "mem128-sim.md"

SIM128K = RTL / "besm6_mem_sim128k.sv"
TB128K = TB / "tb_besm6_mem_sim128k.sv"

WORDS = 131072
PRELOAD_WORDS = 16
PRELOAD_BASES = (0, 65532, 131056)
BOUNDARY = {
    0: 0x111111111111,
    65535: 0x222222222222,
    65536: 0x333333333333,
    131071: 0x444444444444,
}
BYTE_ENABLE_WORD = 0x992233CC00AA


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


def _image_word(k: int) -> int:
    return (0x012345678900 + k) & ((1 << 48) - 1)


def _write_preload(path: Path) -> None:
    path.write_text(
        "".join(f"{_image_word(k):012x}\n" for k in range(PRELOAD_WORDS)),
        encoding="ascii",
    )


def _parse_dump(path: Path) -> list[int]:
    """Parse Icarus $writememh output (skips its '// 0xADDR' comments)."""
    words: list[int] = []
    for raw in path.read_text(encoding="ascii", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("@"):
            # Not emitted by Icarus, but be explicit if a tool does.
            raise AssertionError(f"unexpected address directive in dump: {line}")
        words.append(int(line.split()[0], 16))
    return words


class TestSim128kSource:
    def test_deliverables_exist(self) -> None:
        for path in (SIM128K, TB128K, DOC):
            assert path.is_file(), f"missing {path}"

    def test_backend_contract(self) -> None:
        text = SIM128K.read_text(encoding="utf-8")
        for token in (
            "SIMULATION-ONLY",
            "parameter int    WORDS              = 131072",
            "parameter int    ADDR_W             = 17",
            "input  logic [ADDR_W-1:0]    addr_i",
            "input  logic [5:0]           be_i",
            "ready_q <= req_i",
            "error_q <= req_i && !in_range",
            "$readmemh",
            "$writememh",
            "+SIM128K_INIT",
            "+SIM128K_DUMP",
            "preload_from_file",
            "dump_to_file",
            "ifdef SYNTHESIS",
        ):
            assert token in text, f"missing backend token {token!r}"
        assert "UART" not in text
        assert "DDR3" not in text or "board" in text

    def test_testbench_covers_boundaries(self) -> None:
        text = TB128K.read_text(encoding="utf-8")
        for token in (
            "17'd0,",
            "17'd65535,",
            "17'd65536,",
            "17'd131071,",
            "byte enable lane 0",
            "byte enable lane 5",
            "guard read 0x10000 errors",
            "guard OOB write did not alias to 0",
            "ready low in request cycle",
            "ready high one cycle later",
        ):
            assert token in text, f"missing TB token {token!r}"

    def test_docs_contract(self) -> None:
        text = DOC.read_text(encoding="utf-8")
        for token in (
            "131072",
            "17",
            "MEM_PROFILE=2",
            "BESM6_SIM",
            "$readmemh",
            "$writememh",
            "6,29",
            "BSRAM",
            "DDR3",
            "симуляц",
            "предзагруз",
            "дамп",
        ):
            assert token in text, f"missing docs token {token!r}"


class TestSim128kSimulation:
    def test_boundaries_latency_preload_and_dump(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim

        image = tmp_path / "mem128.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_mem_sim128k",
                "-o", str(image),
                str(SIM128K), str(TB128K),
            ],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=180,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        assert "warning:" not in build.stderr.lower(), build.stderr

        preload = tmp_path / "pre.hex"
        _write_preload(preload)
        dump = tmp_path / "dump.hex"
        run = subprocess.run(
            [
                str(vvp), str(image),
                f"+SIM128K_INIT={preload}",
                f"+SIM128K_DUMP={dump}",
            ],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=300,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_MEM_SIM128K PASS" in out, out[-4000:]
        assert f"preload {PRELOAD_WORDS} words" in out, out[-2000:]

        assert dump.is_file(), "automatic $writememh dump was not written"
        words = _parse_dump(dump)
        assert len(words) == WORDS, f"dump has {len(words)} words, want {WORDS}"

        # The four tested boundaries survive into the dump.
        for address, expected in BOUNDARY.items():
            assert words[address] == expected, (
                f"dump[{address}] = {words[address]:012x}, "
                f"want {expected:012x}"
            )

        # The 64K boundary is not aliased: all four words are distinct.
        assert len(set(words[a] for a in BOUNDARY)) == len(BOUNDARY)

        # Preloaded image words away from the overwritten boundaries.
        for base in PRELOAD_BASES:
            for k in range(PRELOAD_WORDS):
                address = base + k
                if address in BOUNDARY:
                    continue
                assert words[address] == _image_word(k), (
                    f"preload image lost at {address}"
                )

        assert words[0x1234] == BYTE_ENABLE_WORD
