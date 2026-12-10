"""Native OS Dubna boot harness (acceptance L1) -- opt-in slow test.

Static checks always run.  The simulation is opt-in because a full DD boot is
minutes of Icarus time:

    $env:BESM6_OS_BOOT = "1"
    python -X utf8 -m pytest tests/test_besm6_os_boot.py -q

It builds the DD/MS hex images with tools/osdubna_images.py, runs
sv/tb/tb_besm6_os_boot.sv, checks the pult page load, and writes a compact
ODT/1 trace.  The SIMH golden trace is used to report the first divergence;
L1 is allowed to fail (and currently does) -- the test asserts the harness is
alive and honest, not that the OS reached the console.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
TOOLS = ROOT / "tools"

RUN = os.environ.get("BESM6_OS_BOOT") == "1"
MAX_CYCLES = int(os.environ.get("BESM6_OS_BOOT_CYCLES", "2000000"))

SOC_TOP = RTL / "besm6_native_soc_top.sv"
TB_TOP = TB / "tb_besm6_os_boot.sv"
MEDIA = TB / "besm6_os_media.sv"
GOLD_TRACE = ROOT / "docs" / "traces" / "os-dubna" / "trace.jsonl"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_core_pipe.sv",
    RTL / "besm6_cpu_top_pipe.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_bsram.sv",
    RTL / "besm6_mem_sim128k.sv",
    RTL / "besm6_native_io.sv",
    RTL / "besm6_pult.sv",
    SOC_TOP,
    MEDIA,
    TB_TOP,
]


def find_iverilog() -> tuple[Path, Path] | None:
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/tools/b6-toolchain/iverilog-portable/app/bin"),
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class OsBootSourceTests(unittest.TestCase):
    def test_files_exist(self) -> None:
        for path in (SOC_TOP, TB_TOP, MEDIA):
            self.assertTrue(path.is_file(), f"missing {path}")

    def test_soc_instantiates_native_blocks(self) -> None:
        text = SOC_TOP.read_text(encoding="utf-8")
        for token in (
            "module besm6_native_soc_top",
            "besm6_cpu_top_pipe u_cpu",
            "besm6_native_io #(",
            "besm6_pult #(",
            "besm6_mem_sim128k #(",
            "kernel_abi_i(1'b1)",
            "irq_vector_i(9'o501)",
            "grp_wired_i(core_grp_wired)",
            "PULT_SEQUENCER",
        ):
            self.assertIn(token, text, token)

    def test_soc_taps_privileged_vectors_and_002(self) -> None:
        text = SOC_TOP.read_text(encoding="utf-8")
        for token in (
            "ext_vector_valid_o",
            "reg002_we_o",
            "tap_redir_pending_q",
            "extvec_pulse",
            "cmd_opcode(native_cmd_opcode_w)",
            "xc_native_done",
            "xc_native_i(1'b1)",
            "xc_vector_i(1'b1)",
            "cpu_fetch_paddr",
            "cpu_mem_paddr",
            "assign bus_fetch_addr = {7'd0, cpu_fetch_paddr}",
            "assign bus_data_addr  = {7'd0, cpu_mem_paddr}",
            "(cpu_fetch_paddr[16:15] == 2'b00)",
            "(cpu_mem_paddr[16:15] == 2'b00)",
            "panel_fetch_hit",
            "panel_data_hit",
            "panel_write_hit",
        ):
            self.assertIn(token, text, token)

    def test_tb_follows_dubna_ini(self) -> None:
        text = TB_TOP.read_text(encoding="utf-8")
        for token in (
            "CLEAR_W1",
            "CLEAR_W2",
            "CLEAR_W3",
            "TR1_BOOT",
            "TR7_BOOT",
            "17'o2257",
            "start_at(15'o1000",
            "trace_io",
            "trace_window",
            "OSBOOT_FIRST_033_READ",
            "OSBOOT_PULT_PAGES",
        ):
            self.assertIn(token, text, token)

    def test_media_loader_distributes_all_zones(self) -> None:
        text = MEDIA.read_text(encoding="utf-8")
        self.assertIn("input int zones", text)
        self.assertIn("init_buf[z * 1024 + i]", text)
        self.assertIn("start + z * ZONE_WORDS + 8 + i", text)


@unittest.skipUnless(RUN, "set BESM6_OS_BOOT=1 to run the slow L1 boot")
class OsBootIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_l1_boot_and_trace(self) -> None:
        iverilog, vvp = self._require()
        work = Path(tempfile.mkdtemp(prefix="osboot-", dir=tempfile.gettempdir()))
        images = work / "images"
        build = subprocess.run(
            [sys.executable, "-X", "utf8", str(TOOLS / "osdubna_images.py"),
             "boot-extract", "--out", str(images)],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        if build.returncode != 0:
            self.skipTest("boot-extract failed: " + (build.stdout + build.stderr)[-800:])

        # The DD helper reads drum 1 zone 0 and drum 2 zones 28/29, which are
        # outside the 35-zone drum-25 extract.  Pass the full raw .bin images
        # so those reads return the same words as SIMH.
        drum2_bin = None
        try:
            manifest = json.loads(
                (images / "l1-boot-manifest.json").read_text(encoding="utf-8"))
            for art in manifest.get("artifacts", []):
                if art.get("role") == "dd-drum25" and art.get("source"):
                    drum2_bin = Path(art["source"])
                    break
        except (OSError, ValueError):
            drum2_bin = None
        drum1_bin = (drum2_bin.with_name("dubdrum1.bin")
                     if drum2_bin is not None else None)

        vvp_path = work / "os_boot.vvp"
        trace = work / "trace.jsonl"
        compile_cmd = [
            str(iverilog), "-g2012", "-s", "tb_besm6_os_boot",
            "-I", str(RTL), "-o", str(vvp_path), *map(str, SOURCES),
        ]
        compiled = subprocess.run(compile_cmd, cwd=ROOT, capture_output=True,
                                  text=True, timeout=300)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout[-1500:] + compiled.stderr[-1500:])

        run_cmd = [
            str(vvp), str(vvp_path),
            f"+DD_HEX={images / 'dd-drum25.hex'}",
            f"+MS21_HEX={images / 'ms-drum21.hex'}",
            f"+MS22_HEX={images / 'ms-drum22.hex'}",
            f"+TRACE={trace}",
            f"+DD_MAX={MAX_CYCLES}",
        ]
        if drum1_bin is not None and drum1_bin.is_file():
            run_cmd.append(f"+DRUM1_BIN={drum1_bin}")
        if drum2_bin is not None and drum2_bin.is_file():
            run_cmd.append(f"+DRUM2_BIN={drum2_bin}")
        run = subprocess.run(run_cmd, cwd=ROOT, capture_output=True, text=True,
                             timeout=1800)
        out = run.stdout + run.stderr
        self.assertIn("OSBOOT_START", out)
        self.assertIn("OSBOOT_DONE", out, out[-1500:])
        self.assertNotIn("OSBOOT_ERROR cannot open trace", out)

        m = re.search(r"OSBOOT_PULT_PAGES ok=(\d+)/32", out)
        self.assertIsNotNone(m, out[-1500:])
        pages_ok = int(m.group(1))
        self.assertEqual(pages_ok, 32, out[-1500:])

        m = re.search(r"OSBOOT_PHASE dd ok=(\d+) why=(\w+) cycles=(\d+) pc=0o([0-7]+)",
                      out)
        self.assertIsNotNone(m, out[-1500:])
        dd_ok, dd_why, dd_cycles, dd_pc = m.groups()
        # The `0o175` sentinel check (`mem[077777]` vs `mem[0405]`) must pass;
        # a stop at `0o216` is the old DD sentinel failure, not a valid run.
        self.assertNotEqual(dd_pc, "216",
                            "DD still halts at the 0o175 sentinel check")

        self.assertTrue(trace.is_file(), "trace file was not written")
        events = []
        for line in trace.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                events.append(json.loads(line))
        privileged = [e for e in events
                      if e.get("kind") in ("io", "reg")]
        first_text = ""
        if privileged:
            e = privileged[0]
            first_text = (f"{e['kind']} {e.get('op')} {e.get('dir')} "
                          f"{e.get('target')} pc={e.get('pc')}")

        compare_path = work / "compare.json"
        divergence = None
        coverage = None
        if GOLD_TRACE.is_file():
            cmp = subprocess.run(
                [sys.executable, "-X", "utf8",
                 str(TOOLS / "os_dubna_trace_compare.py"),
                 "--trace", str(GOLD_TRACE), "--rtl-trace", str(trace),
                 "--out", str(compare_path)],
                cwd=ROOT, capture_output=True, text=True, timeout=300)
            if compare_path.is_file():
                data = json.loads(compare_path.read_text(encoding="utf-8"))
                rtl = data.get("rtl") or {}
                coverage = rtl.get("coverage")
                divergence = rtl.get("firstDivergence")
            _ = cmp

        print("\nOSBOOT_L1_REPORT")
        print(f"  pult_pages={pages_ok}/32")
        print(f"  dd_ok={dd_ok} dd_why={dd_why} dd_cycles={dd_cycles} dd_pc=0o{dd_pc}")
        print(f"  trace_events={len(events)} privileged={len(privileged)}")
        print(f"  first_privileged={first_text or 'none'}")
        print(f"  simh_trace_coverage={coverage}")
        print(f"  first_divergence={divergence}")

        # The harness is valid even when L1 is not reached; assert it is not
        # silently empty and that the pult path loaded the full DD image.
        self.assertGreater(len(events), 0)


if __name__ == "__main__":
    unittest.main()
