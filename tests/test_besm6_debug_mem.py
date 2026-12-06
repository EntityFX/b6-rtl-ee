"""Tests for the MEMORY page, grouped-octal DEBUG/MEMORY rendering and the
read-only debug-memory seam.

The simulation layer writes a known word image through the normal memory port,
selects the MEM page with UART F4, and checks the framebuffer text against the
same grouped-octal formatter used by the RTL.  A second directed test covers
the debug read port on ``besm6_mem_bsram`` itself.  The optional synthesis test
maps ``besm6_tang_video_ui`` with Yosys/slang and reports LUT/BSRAM.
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
DOC = ROOT / "docs" / "menu-ui-design.md"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_video_pkg.sv",
    RTL / "besm6_mem_debug_mux.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_font8x16.sv",
    RTL / "besm6_font5x10.sv",
    RTL / "besm6_video_text.sv",
    RTL / "besm6_ps2_rx.sv",
    RTL / "besm6_ui_keys.sv",
    RTL / "besm6_uart_key.sv",
    RTL / "besm6_cdc_char_fifo.sv",
    RTL / "besm6_cdc_word_fifo.sv",
    RTL / "besm6_cdc_bundle.sv",
    RTL / "besm6_debug_mem.sv",
    RTL / "besm6_tang_input.sv",
    RTL / "besm6_tang_clock.sv",
    RTL / "besm6_input_frontend.sv",
    RTL / "besm6_tang_video_ui.sv",
    TB / "tb_besm6_debug_mem.sv",
]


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


def _octal(value: int, bits: int) -> str:
    digits = (bits + 2) // 3
    raw = "".join(
        "01234567"[(value >> (3 * (digits - 1 - i))) & 7]
        for i in range(digits)
    )
    lead = digits % 3 or 3
    out = raw[:lead]
    for i in range(lead, digits, 3):
        out += " " + raw[i:i + 3]
    return out


def _parse_rows(out: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split(" ", 2)
        if len(parts) != 3 or parts[0] != "MEMROW":
            continue
        rows[parts[1]] = parts[2]
    return rows


class TestDebugMemSource:
    def test_deliverables_exist(self) -> None:
        for path in (*SOURCES, DOC):
            assert path.is_file(), f"missing {path}"

    def test_memory_debug_port(self) -> None:
        mux = (RTL / "besm6_mem_debug_mux.sv").read_text(encoding="utf-8")
        for token in ("dbg_req_i", "dbg_ack_o", "cpu_ready_o", "idle",
                      "single CPU port"):
            assert token in mux, f"missing mux token {token!r}"
        bsram = (RTL / "besm6_mem_bsram.sv").read_text(encoding="utf-8")
        assert "dbg_en_i" not in bsram, "single-port BSRAM must not gain a second read port"

    def test_debug_mem_engine_and_cdc(self) -> None:
        text = (RTL / "besm6_debug_mem.sv").read_text(encoding="utf-8")
        for token in ("K_DATA", "K_HDR", "K_CMT", "NAV_UP", "NAV_PGDN",
                      "m_at", "M1..M15"):
            assert token in text, f"missing debug-mem token {token!r}"
        fifo = (RTL / "common" / "besm6_cdc_word_fifo.sv").read_text(encoding="utf-8")
        assert "bundled-data" in fifo
        assert "send_toggle_q" in fifo and "ack_toggle_q" in fifo

    def test_video_text_octal_and_pages(self) -> None:
        text = (RTL / "besm6_video_text.sv").read_text(encoding="utf-8")
        # Pure rendering functions are split into include fragments; the source
        # contract covers both the owner and its fragments.
        text += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "video").glob("*.svh"))
        )
        for token in ("oct_field_char", "oct_addr_char", "BESM-6 MEMORY DUMP",
                      "MEM_WPR", "MEM_ROWS", "WIDE128 ? 5 : 3",
                      "WIDE128 ? 24 : 16", "M0..M15", "DECIMAL", "M1..M15"):
            assert token in text, f"missing video token {token!r}"
        assert "hex_at({16'd0, dbg_a}" not in text


class TestMemoryDebugPort:
    def test_bsram_debug_read(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "mem_dbg_min.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_mem_dbg_min",
                "-I", str(RTL), "-o", str(image),
                str(RTL / "besm6_mem_bsram.sv"),
                str(RTL / "besm6_mem_debug_mux.sv"),
                str(TB / "tb_mem_dbg_min.sv"),
            ],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=120,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=120,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "DBG 0123456789ab PASS" in out, out


class TestDebugMemSimulation:
    def test_memory_page(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "debug_mem.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-s", "tb_besm6_debug_mem",
                "-I", str(RTL), "-o", str(image), *map(str, SOURCES),
            ],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=600,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=900,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_DEBUG_MEM PASS" in out, out[-4000:]

        rows = _parse_rows(out)
        assert rows["PC"].startswith(
            "00020  "
            + _octal(0x0123456789AB, 48) + "  "
            + _octal(0xFEDCBA987654, 48) + "  "
            + _octal(0x000000000001, 48)
        ), rows["PC"]
        # One-row scroll: base 0x13, word 0x00000000ABCD.
        assert rows["SCROLL"].startswith(
            "00023  " + _octal(0x00000000ABCD, 48)
        ), rows["SCROLL"]
        # Page down: base 0x43, word 0x0000000BADF00D.
        assert rows["PGDN"].startswith(
            "00103  " + _octal(0x0000000BADF00D, 48)
        ), rows["PGDN"]
        # EA jump: base 0x20, word 0x111122223333.
        assert rows["EA"].startswith(
            "00040  " + _octal(0x111122223333, 48)
        ), rows["EA"]
        # Selected M1 jump: base 0x30, word 0x444455556666.
        assert rows["M1"].startswith(
            "00060  " + _octal(0x444455556666, 48)
        ), rows["M1"]
        # R refresh leaves the window unchanged.
        assert rows["REFRESH"].startswith("00060  "), rows["REFRESH"]
        assert "VGA DE=2048 NONZERO=" in out
        assert "X=0" in out

    def test_memory_page_wide128(self, tmp_path: Path) -> None:
        sim = _find_iverilog()
        if sim is None:
            pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        image = tmp_path / "debug_mem_wide.vvp"
        build = subprocess.run(
            [
                str(iverilog), "-g2012", "-DTB_WIDE128",
                "-s", "tb_besm6_debug_mem",
                "-I", str(RTL), "-o", str(image), *map(str, SOURCES),
            ],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=600,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=900,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out
        assert "TB_BESM6_DEBUG_MEM PASS" in out, out[-4000:]
        rows = _parse_rows(out)
        # WIDE128 uses five words per row; the first four are the same known
        # image words as the 80-column test.
        assert rows["PC"].startswith(
            "00020  "
            + _octal(0x0123456789AB, 48) + "  "
            + _octal(0xFEDCBA987654, 48) + "  "
            + _octal(0x000000000001, 48) + "  "
            + _octal(0x00000000ABCD, 48)
        ), rows["PC"]
        assert "X=0" in out


def _find_yosys() -> Path | None:
    which = shutil.which("yosys")
    if which:
        return Path(which)
    temp = Path(tempfile.gettempdir())
    candidate = temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin" / "yosys.exe"
    return candidate if candidate.is_file() else None


class TestDebugMemSynth:
    def test_module_mapping(self, tmp_path: Path) -> None:
        yosys = _find_yosys()
        if yosys is None:
            pytest.skip("Yosys not found")
        script = tmp_path / "debug_mem.ys"
        script.write_text(
            "read_slang -j 1 --unroll-limit 16000 --single-unit --no-proc "
            "-f fpga/common/besm6_tang_vga_video.f "
            "--top besm6_tang_video_ui\n"
            "synth_gowin -family gw5a -top besm6_tang_video_ui -noiopads\n"
            "stat\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        root = Path(tempfile.gettempdir()) / "opencode" / "oss-cad" / "oss-cad-suite"
        if root.is_dir():
            env["PATH"] = f"{root / 'lib'};{root / 'bin'};{env.get('PATH', '')}"
        run = subprocess.run(
            [str(yosys), "-Q", "-s", str(script)],
            cwd=ROOT, capture_output=True, text=True, errors="replace",
            timeout=900, env=env,
        )
        out = run.stdout + run.stderr
        assert run.returncode == 0, out[-4000:]
        assert "DPX9B" in out or "SDPX9B" in out, out[-2000:]
        assert "LUT4" in out, out[-2000:]
