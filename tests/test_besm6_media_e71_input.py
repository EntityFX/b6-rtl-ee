"""Directed E71 flags==6 terminal-input tests.

Three layers are checked without a full Verilator build:

1. ``tb_besm6_media_e71_input`` (Icarus) drives the RTL ``besm6_media`` byte
   handshake: a queued line is written as KOI-7 + NUL, an empty queue keeps the
   service busy but does not block simulation, and a second line reuses the
   accumulator.
2. A small native C++ harness links the hybrid DPI adapter/model and proves
   ``push_line``/``input_ready``/``service(57, flags=6)``/``input_taken`` and
   the immediate failure on an empty queue.
3. Source checks pin the Verilator shim's ``S_IN_WAIT`` and the batch-safe
   ``input_enabled`` gate.

The RTL/hybrid split is intentional: Icarus does not import DPI-C, so the DPI
queue itself is exercised by the native harness, while Icarus exercises the
exact E71 byte/memory semantics.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.test_besm6_service_fabric import find_iverilog
from tests.rtl_paths import RtlRoot

ROOT = Path(__file__).resolve().parents[1]
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
HYBRID = ROOT / "hybrid"


def test_e71_input_rtl_directed() -> None:
    sim = find_iverilog()
    if sim is None:
        import pytest
        pytest.skip("Icarus not found; set IVERILOG_BIN or install Icarus")
    iverilog, vvp = sim
    with tempfile.TemporaryDirectory(prefix="besm6_e71_input_") as tmp:
        tmp = Path(tmp)
        image = tmp / "e71_input.vvp"
        build = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_media_e71_input",
             "-I", str(RTL), "-o", str(image),
             str(RTL / "besm6_media.sv"),
             str(TB / "tb_besm6_media_e71_input.sv")],
            cwd=ROOT, capture_output=True, text=True, timeout=180,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(vvp), str(image)], cwd=ROOT, capture_output=True,
            text=True, timeout=120,
        )
    out = run.stdout + run.stderr
    assert run.returncode == 0, out
    assert "E71_INPUT_TB PASS" in out, out
    assert "E71_INPUT_LINE" in out
    assert "E71_INPUT_EMPTY nonblocking=1" in out
    assert "E71_INPUT_SECOND" in out
    assert "FAIL" not in out


CXX_HARNESS = r"""
#include "media_dpi.h"
#include <cstdint>
#include <cstdio>

static uint64_t byte_at(uint64_t word, int index) {
    return (word >> (40 - index * 8)) & 0xFFu;
}

int main() {
    besm6_media_dpi_reset();
    besm6_media_dpi_set_input_enabled(1);
    besm6_media_dpi_set_m(0, 0);

    const uint64_t ctrl = (6ull << 39) | (50ull << 24) | 60ull;
    besm6_media_dpi_guest_begin();
    besm6_media_dpi_guest_write(40, static_cast<int64_t>(ctrl));

    if (besm6_media_dpi_input_ready() != 0) return 10;
    besm6_media_dpi_push_line("WA");
    if (besm6_media_dpi_input_ready() != 1) return 11;

    int64_t a = 0;
    int a_we = 0, halt = 0, trap = 0, unsup = 0;
    int status = besm6_media_dpi_service(
        57, 40, 0, 0, &a, &a_we, &halt, &trap, &unsup);
    if (status != 0 || trap != 0 || unsup != 0) return 12;
    if (besm6_media_dpi_input_taken() != 1) return 13;

    int found = 0;
    const int n = besm6_media_dpi_dirty_count();
    for (int i = 0; i < n; ++i) {
        if (besm6_media_dpi_dirty_addr(i) != 50) continue;
        const uint64_t w = static_cast<uint64_t>(besm6_media_dpi_dirty_word(i));
        if (byte_at(w, 0) != 'W' || byte_at(w, 1) != 'A' ||
            byte_at(w, 2) != 0)
            return 14;
        found = 1;
    }
    if (!found) return 15;

    /* Empty queue: a direct service call must fail immediately, not block. */
    besm6_media_dpi_guest_begin();
    besm6_media_dpi_guest_write(40, static_cast<int64_t>(ctrl));
    status = besm6_media_dpi_service(
        57, 40, 0, 0, &a, &a_we, &halt, &trap, &unsup);
    if (status == 0) return 16;

    /* The machine reset at time zero must not discard a scripted line. */
    besm6_media_dpi_push_line("Q");
    besm6_media_dpi_reset();
    if (besm6_media_dpi_input_ready() != 1) return 17;

    /* Disabled input keeps the old unsupported refusal for batch jobs. */
    besm6_media_dpi_set_input_enabled(0);
    besm6_media_dpi_guest_begin();
    besm6_media_dpi_guest_write(40, static_cast<int64_t>(ctrl));
    status = besm6_media_dpi_service(
        57, 40, 0, 0, &a, &a_we, &halt, &trap, &unsup);
    if (status != 2 || unsup != 1) return 18;

    std::printf("DPI_INPUT_PASS\n");
    return 0;
}
"""


def _find_cxx() -> Path | None:
    for candidate in (os.environ.get("CXX"), shutil.which("g++"),
                      r"C:\mingw64\bin\g++.exe"):
        if not candidate:
            continue
        path = Path(candidate)
        if path.is_file():
            return path
    return None


def test_hybrid_dpi_line_queue() -> None:
    cxx = _find_cxx()
    if cxx is None:
        import pytest
        pytest.skip("g++ not found; set CXX or install MinGW")
    with tempfile.TemporaryDirectory(prefix="besm6_dpi_input_") as tmp:
        tmp = Path(tmp)
        source = tmp / "dpi_input.cpp"
        source.write_text(CXX_HARNESS, encoding="utf-8")
        exe = tmp / "dpi_input.exe"
        build = subprocess.run(
            [str(cxx), "-std=c++17", "-O0", "-static",
             "-I", str(HYBRID), "-I", str(HYBRID / "vendor"),
             "-o", str(exe), str(source),
             str(HYBRID / "media_dpi.cpp"),
             str(HYBRID / "vendor" / "media_model.cpp"),
             str(HYBRID / "vendor" / "media_capi.cpp")],
            cwd=ROOT, capture_output=True, text=True, timeout=180,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        run = subprocess.run(
            [str(exe)], cwd=ROOT, capture_output=True, text=True,
            timeout=60,
        )
    out = run.stdout + run.stderr
    assert run.returncode == 0, out
    assert "DPI_INPUT_PASS" in out, out


def test_dpi_shim_has_nonblocking_wait() -> None:
    shim = (RTL / "services" / "besm6_media_dpi.sv").read_text(
        encoding="utf-8")
    assert "S_IN_WAIT" in shim
    assert "besm6_media_dpi_input_ready" in shim
    assert "besm6_media_dpi_input_enabled" in shim
    assert "flush_input_q" in shim

    adapter = (HYBRID / "media_dpi.h").read_text(encoding="utf-8")
    for token in ("besm6_media_dpi_push_line", "besm6_media_dpi_input_ready",
                  "besm6_media_dpi_input_enabled",
                  "besm6_media_dpi_input_taken"):
        assert token in adapter

    model = (HYBRID / "vendor" / "media_model.cpp").read_text(
        encoding="utf-8")
    assert "flags == 6" in model
    assert "utf8_to_koi7" in model

    media = (RTL / "services" / "besm6_media.sv").read_text(encoding="utf-8")
    assert "E71_INPUT_ENABLE" in media
    assert "e71_in_valid" in media
    assert "ST_E71_IN" in media

    main = (ROOT / "verilator" / "hybrid" / "sim_hybrid_main.cpp").read_text(
        encoding="utf-8")
    assert "push_current_line" in main
    assert "sim_char_out" in main

    tb = (TB / "besm6_machine_tb.sv").read_text(encoding="utf-8")
    assert "sim_char_out" in tb
    assert "INTERACTIVE" in tb
    assert "MAXC" in tb

    build = (ROOT / "verilator" / "hybrid" /
             "build_hybrid_machine.ps1").read_text(encoding="utf-8")
    assert 'Alias("Interactive")' in build
    assert "sim_hybrid_main.cpp" in build
    assert '"--binary", "--timing", "--build-jobs"' in build
