"""Directed MONSYS cold-boot / loader execution test.

This test proves a bounded, honest boundary:

* SRAM starts at zero.  The internal ROM copy in ``besm6_soc_complete_top``
  writes the 12 loader words at 1032..1043 and the 9 table words at
  1536..1544 through the service bus, then releases the CPU at K=1032/H=0.
* The real ``tapes/monsys.9`` image is loaded into the external dense-disk
  media model.  ``besm6_soc_monsys_top`` attaches it on unit 24, matching the
  C# ``MonsysBootstrapper`` mount, and E70 physIo unit 17 follows the
  ``MapDrumToDisk(17, 24)`` policy.
* The first 33 retired instructions must match a typed C# reference trace
  through the MONSYS entry point K=0o53401 (retired index 32).

The test does **not** claim a full MONSYS OS boot.  It checks the first 120
retire boundaries against the embedded C# trace (K/H/opcode/A/M1/M15),
including the two-step XTS at K=0o53425/H=1 and its successor.  Execution is
bounded and reports the final state; reaching the cycle limit is not an OS
boot proof or a diagnosis of the next blocker.  The disk hex is generated in a
temporary directory from the checked-in tape image.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

TOP = RTL / "besm6_soc_monsys_top.sv"
TB_TOP = TB / "tb_besm6_soc_monsys.sv"
MONSYS = ROOT / "tapes" / "monsys.9"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_extracode.sv",
    RTL / "besm6_core.sv",
    RTL / "besm6_cpu_top.sv",
    RTL / "besm6_cpu_top_pipe.sv",
    RTL / "besm6_boot_rom.sv",
    RTL / "besm6_boot_copy.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    RTL / "besm6_math.sv",
    RTL / "besm6_print.sv",
    RTL / "besm6_media.sv",
    RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
    RTL / "besm6_periph_bridge.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_timer.sv",
    RTL / "besm6_soc_complete_top.sv",
    TOP,
    TB / "besm6_media_mem_sim.sv",
    TB_TOP,
]

# Typed C# reference, state BEFORE each instruction.  The loader reaches the
# MONSYS entry point at retired index 32.  Columns:
#   index, K (octal), H, canonical opcode, A, M1 (octal), M15 (octal)
LOADER_REFERENCE = [
    (0, 0o02010, 0, 68, 0x000000000000, 0o00000, 0o00000),
    (1, 0o02010, 1, 56, 0x000000000000, 0o77773, 0o00000),
    (2, 0o02011, 0, 8, 0x000000000000, 0o77773, 0o00000),
    (3, 0o02011, 1, 0, 0x00c00001101d, 0o77773, 0o00000),
    (4, 0o02012, 0, 8, 0x00c00001101d, 0o77773, 0o00000),
    (5, 0o02012, 1, 0, 0xa6fb29cf4280, 0o77773, 0o00000),
    (6, 0o02013, 0, 68, 0xa6fb29cf4280, 0o77773, 0o00000),
    (7, 0o02013, 1, 66, 0xa6fb29cf4280, 0o77773, 0o53401),
    (8, 0o02014, 0, 56, 0xa6fb29cf4280, 0o77773, 0o53401),
    (9, 0o02015, 0, 79, 0xa6fb29cf4280, 0o77773, 0o53401),
    (10, 0o02014, 0, 56, 0xa6fb29cf4280, 0o77774, 0o53401),
    (11, 0o02015, 0, 79, 0xa6fb29cf4280, 0o77774, 0o53401),
    (12, 0o02014, 0, 56, 0xa6fb29cf4280, 0o77775, 0o53401),
    (13, 0o02015, 0, 79, 0xa6fb29cf4280, 0o77775, 0o53401),
    (14, 0o02014, 0, 56, 0xa6fb29cf4280, 0o77776, 0o53401),
    (15, 0o02015, 0, 79, 0xa6fb29cf4280, 0o77776, 0o53401),
    (16, 0o02014, 0, 56, 0xa6fb29cf4280, 0o77777, 0o53401),
    (17, 0o02015, 0, 79, 0xa6fb29cf4280, 0o77777, 0o53401),
    (18, 0o02014, 0, 56, 0xa6fb29cf4280, 0o00000, 0o53401),
    (19, 0o02015, 0, 79, 0xa6fb29cf4280, 0o00000, 0o53401),
    (20, 0o02015, 1, 34, 0xa6fb29cf4280, 0o00000, 0o53401),
    (21, 0o02016, 0, 0, 0x000000005701, 0o00000, 0o53401),
    (22, 0o02016, 1, 56, 0x000000005701, 0o00000, 0o53401),
    (23, 0o02017, 0, 8, 0x000000005701, 0o00000, 0o53401),
    (24, 0o02017, 1, 32, 0x001900000384, 0o00000, 0o53401),
    (25, 0o02020, 0, 0, 0x001900000384, 0o00000, 0o53401),
    (26, 0o02020, 1, 11, 0x001900000384, 0o00000, 0o53401),
    (27, 0o02021, 0, 0, 0x00190000038c, 0o00000, 0o53401),
    (28, 0o02021, 1, 8, 0x00190000038c, 0o00000, 0o53401),
    (29, 0o02022, 0, 0, 0xa6ec35d2386c, 0o00000, 0o53401),
    (30, 0o02022, 1, 68, 0xa6ec35d2386c, 0o00000, 0o53401),
    (31, 0o02023, 0, 72, 0xa6ec35d2386c, 0o00000, 0o53401),
    (32, 0o53401, 0, 0, 0xa6ec35d2386c, 0o00000, 0o53401),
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
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt"
                                else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def write_disk_hex(tape: Path, out: Path) -> int:
    data = tape.read_bytes()
    if len(data) % 6:
        raise AssertionError("monsys.9 is not a multiple of six bytes")
    words = len(data) // 6
    with out.open("w", encoding="ascii", newline="\n") as stream:
        stream.write("@000000\n")
        for offset in range(0, len(data), 6):
            word = int.from_bytes(data[offset:offset + 6], "big")
            stream.write(f"{word & ((1 << 48) - 1):012X}\n")
    return words


class MonsysSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        for path in (TOP, TB_TOP):
            if not path.is_file():
                raise AssertionError(f"missing {path}")
        cls.top = TOP.read_text(encoding="utf-8")
        cls.tb = TB_TOP.read_text(encoding="utf-8")

    def test_top_wraps_complete_soc_and_attaches_disk_24(self):
        self.assertRegex(self.top,
                         r"module\s+besm6_soc_monsys_top\s*(#|\()")
        self.assertIn("besm6_soc_complete_top u_soc", self.top)
        self.assertIn("MONSYS_DISK_UNIT = 6'd24", self.top)
        self.assertIn("media_config_we_i(media_config_we)", self.top)
        self.assertIn("media_present_i(1'b1)", self.top)
        self.assertIn("media_writable_i(1'b1)", self.top)
        # The simulation-only media backing store stays in the testbench.
        self.assertNotIn("besm6_media_mem_sim u_", self.top)
        self.assertNotIn("besm6_media_mem_sim (", self.top)

    def test_native_profile_controls_are_exposed_with_hosted_defaults(self):
        # The MONSYS top must expose the profile/bitmap to both the
        # observational supervisor and the hosted wrapper, while its defaults
        # and the MMU bypass stay the legacy hosted configuration.
        self.assertIn("input  logic        profile_hosted_i = 1'b1", self.top)
        self.assertIn("input  logic [79:0] service_present_i = {80{1'b1}}",
                      self.top)
        self.assertIn("output logic        profile_hosted_o", self.top)
        self.assertIn("output logic [79:0] service_present_o", self.top)
        self.assertIn(".sup_profile_hosted_i(profile_hosted_i)", self.top)
        self.assertIn(".sup_service_present_i(service_present_i)", self.top)
        self.assertIn(".sup_profile_hosted_o(profile_hosted_o)", self.top)
        self.assertIn(".sup_service_present_o(service_present_o)", self.top)
        self.assertIn(".profile_hosted_i(profile_hosted_i)", self.top)
        self.assertIn(".service_present_i(service_present_i)", self.top)
        # MMU controls default to the legacy bypass=1 slice, but are exposed so
        # a directed native test can translate guest pages.
        self.assertIn("input  logic        mmu_bypass_i = 1'b1", self.top)
        self.assertIn(".mmu_bypass_i(mmu_bypass_i)", self.top)

    def test_top_has_no_simulation_constructs(self):
        for token in ("$display", "$write", "$readmemh", "$value$plusargs",
                      "$fopen", "$fwrite", "initial begin", "always #"):
            self.assertNotIn(token, self.top, f"RTL contains {token}")
        self.assertIsNone(re.search(r"\$[A-Za-z_]", self.top),
                          "RTL contains a system task/function")

    def test_testbench_has_zero_ram_media_and_explicit_timeouts(self):
        # The 21 bootstrap words are produced by the ROM copy, not a fixture.
        self.assertIn("mem_clear", self.tb)
        self.assertNotIn("$readmemh(mem_file, mem)", self.tb)
        self.assertIn("besm6_media_mem_sim u_media_mem", self.tb)
        self.assertIn('"DISK=%s"', self.tb)
        self.assertIn("MAX_BOOT_CYCLES", self.tb)
        self.assertIn("MAX_RUN_CYCLES", self.tb)
        self.assertIn("STALL_LIMIT", self.tb)
        self.assertIn("MONSYS_LOADER PASS", self.tb)
        self.assertIn("MONSYS_OS_BLOCKER", self.tb)
        self.assertIn("MONSYS_ENTRY", self.tb)
        self.assertIn("MONSYS_FIRST_DIVERGENCE", self.tb)

    def test_tape_is_a_288_zone_dense_disk(self):
        self.assertTrue(MONSYS.is_file(), f"missing {MONSYS}")
        self.assertEqual(MONSYS.stat().st_size, 288 * 1024 * 6)


class MonsysIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_soc_monsys_"))
        cls.out = cls.tmp / "tb_besm6_soc_monsys.vvp"
        cls.disk_hex = cls.tmp / "monsys_disk.hex"
        cls.compile_rc = None
        cls.compile_log = "no simulator"
        cls.disk_words = 0
        if cls.sim is not None:
            iverilog, _ = cls.sim
            cmd = [str(iverilog), "-g2012",
                   "-s", "tb_besm6_soc_monsys",
                   "-I", str(RTL), "-o", str(cls.out),
                   *map(str, SOURCES)]
            compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                      text=True, timeout=300)
            cls.compile_rc = compiled.returncode
            cls.compile_log = compiled.stdout + compiled.stderr
        if MONSYS.is_file():
            cls.disk_words = write_disk_hex(MONSYS, cls.disk_hex)

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        if not MONSYS.is_file():
            self.skipTest(f"missing tape image {MONSYS}")
        return self.sim

    def test_elaboration(self):
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)

    def test_optional_retire_trace_and_memory_dump(self):
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)
        dump = self.tmp / "trace-check-memory.hex"
        run = subprocess.run(
            [str(self.sim[1]), str(self.out), f"+DISK={self.disk_hex}",
             "+MONSYS_TRACE_ALL", "+MAX_RETIRED=120", f"+DUMPMEM={dump}"],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, out)
        self.assertIn("TB_BESM6_SOC_MONSYS PASS", out)
        self.assertNotIn("MONSYS_DIVERGE", out)
        traces = [line for line in out.splitlines() if line.startswith("TRACE ")]
        self.assertEqual(len(traces), 120, out)
        self.assertIn("ret=120 ", traces[-1])
        self.assertIn("MFLAT=", traces[-1])
        self.assertTrue(dump.is_file(), out)

    def test_loader_trace_and_first_blocker(self):
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)
        self.assertEqual(self.disk_words, 288 * 1024)
        _, vvp = self.sim
        run = subprocess.run(
            [str(vvp), str(self.out), f"+DISK={self.disk_hex}"],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        out = run.stdout + run.stderr

        # Cold boot creates exactly the 21 words from zero SRAM.
        self.assertIn("MONSYS_BOOT K=2010 H=0 writes=21 overlay=0", out)

        # Loader execution reaches the documented MONSYS entry point.
        self.assertIn("MONSYS_ENTRY ret=32 K=53401 H=0 op=0", out)
        self.assertRegex(out, r"MONSYS_LOADER PASS entry_ret=32 committed=\d+ first_div=0")

        # No architectural divergence in the compared reference window.
        self.assertNotIn("MONSYS_DIVERGE", out)
        self.assertNotIn("MONSYS_FAIL", out)
        self.assertNotIn("TB_BESM6_SOC_MONSYS FAIL", out)
        self.assertNotIn("timeout", out.lower())

        # XTS and the following instruction must retire and match the C#
        # window; formerly the second memory request remained blocked forever.
        self.assertIn("MONSYS_TRACE ret=109 K=53425 H=1 op=3", out)
        self.assertIn("MONSYS_TRACE ret=110 K=53426 H=0 op=0", out)
        match = re.search(r"MONSYS_LOADER PASS entry_ret=32 committed=(\d+) first_div=0", out)
        self.assertIsNotNone(match, out)
        self.assertGreaterEqual(int(match.group(1)), 120, out)
        self.assertIn("MONSYS_OS_BLOCKER reason=CYCLE_LIMIT", out)
        self.assertIn(
            "TB_BESM6_SOC_MONSYS PASS proof=loader-entry", out)
        # No OS terminal output was produced before the blocker.
        self.assertNotIn("MONSYS_CHARS", out)

        # Independently re-check the first 33 retired instructions against the
        # C# typed reference.
        trace = {}
        pattern = re.compile(
            r"^MONSYS_TRACE ret=(\d+) K=([0-7]+) H=(\d+) op=(\d+) "
            r"A=([0-9a-fA-F]+) M1=([0-7]+) M15=([0-7]+)$",
            re.MULTILINE)
        for match in pattern.finditer(out):
            index = int(match.group(1))
            trace[index] = (
                index,
                int(match.group(2), 8),
                int(match.group(3)),
                int(match.group(4)),
                int(match.group(5), 16),
                int(match.group(6), 8),
                int(match.group(7), 8),
            )
        for expected in LOADER_REFERENCE:
            self.assertIn(expected[0], trace, out)
            self.assertEqual(trace[expected[0]], expected, out)


if __name__ == "__main__":
    unittest.main()
