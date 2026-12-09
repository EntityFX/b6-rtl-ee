"""Checks for the native privileged-I/O platform (OS Dubna).

Two kinds of checks:

* source checks that ``besm6_native_io.sv`` is a synthesizable RTL block
  (no ``initial`` block, no ``$readmemh``) and that 032 is implemented as an
  alias of 033 through the ``ext32_en`` mode, not as a separate printer map;
* an Icarus Verilog run of ``sv/tb/besm6_native_io_tb.sv``.  The TB covers
  the drum worked example (control word 001420024), the disk two-step
  protocol, ГРП/МГРП and ПРП/МПРП semantics, READY/READY2, ОШМ, the timer,
  the TR1-TR7 panel inputs (including the pult-9 ``0140 1200`` boot word),
  the Consul path, the OS-Dubna Videoton/Consul console (033 0140 output,
  033 4155/4173 input), the printer and both ext32 modes.  The directed
  core-level 033 4155 + C/ApplyC -> EA 0o4173 check lives in
  tests/test_besm6_rtl.py scenario 8.

The simulation test is skipped when Icarus is absent, like the other RTL
simulation tests.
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
DOC = ROOT / "docs" / "native-io.md"


def find_iverilog() -> tuple[Path, Path] | None:
    """Return (iverilog, vvp) from PATH, IVERILOG_BIN or a local portable copy."""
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
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


class NativeIoRtlSource(unittest.TestCase):
    def test_sources_exist(self):
        self.assertTrue((RTL / "besm6_native_io.sv").is_file(),
                        "missing RTL source: besm6_native_io.sv")
        self.assertTrue((TB / "besm6_native_io_tb.sv").is_file(),
                        "missing testbench: besm6_native_io_tb.sv")
        self.assertTrue((TB / "besm6_timer_tb.sv").is_file(),
                        "missing testbench: besm6_timer_tb.sv")
        self.assertTrue(DOC.is_file(), "missing docs/native-io.md")

    def test_no_initial_or_readmemh(self):
        code = strip_comments((RTL / "besm6_native_io.sv").read_text(encoding="utf-8"))
        self.assertNotRegex(code, r"\binitial\b",
                            "besm6_native_io.sv contains an initial block")
        self.assertNotIn("$readmemh", code,
                         "besm6_native_io.sv contains $readmemh")

    def test_ext32_is_an_alias_of_033(self):
        code = strip_comments((RTL / "besm6_native_io.sv").read_text(encoding="utf-8"))
        self.assertIn("ext32_en", code,
                      "032 mode must be selectable at run time")
        self.assertIn("ext32_mode", code,
                      "the 033 decode must include the ext32 mode")
        # The alias must be part of the same 033 command path, not a printer
        # register map: there must be no 032-only address case.
        self.assertIn("cmd_opcode == 6'o32", code)
        self.assertNotIn("032 printer", code.lower())

    def test_panel_inputs_are_switch_registers(self):
        code = strip_comments((RTL / "besm6_native_io.sv").read_text(encoding="utf-8"))
        for name in ("panel1_i", "panel2_i", "panel3_i", "panel4_i",
                     "panel5_i", "panel6_i", "panel7_i"):
            self.assertIn(name, code, f"missing switch-register input {name}")

    def test_videoton_console_4155_and_0140(self):
        """033 4155 is the OS-Dubna operator input; 033 0140 is bit-serial."""
        code = strip_comments((RTL / "besm6_native_io.sv").read_text(encoding="utf-8"))
        # The real OS path is 4173 (4155 + C=016/ApplyC); 4155 is the C=0
        # fallback.  Both must read the same Consul 1 character source, and
        # 4173 must no longer be the punch-card zero stub.
        for alias in ("155", "173"):
            self.assertRegex(
                code,
                rf"7'o{alias}:\s*begin\s+rd_val\s*=\s*\{{40'd0,\s*cons_rx0_q\}}",
                f"033 4{alias} must read cons_rx0_q",
            )
        self.assertIn("7'o170, 7'o171, 7'o172:", code,
                      "04173 must not stay in the punch-card zero stub list")
        self.assertIn("7'o140:", code, "033 0140 output must stay implemented")
        doc = DOC.read_text(encoding="utf-8")
        for token in ("4155", "4173", "0140", "0o16", "M16", "ApplyC", "чётн"):
            self.assertIn(token, doc, f"docs/native-io.md must document {token}")
        self.assertNotIn("не моделирует `M20`", doc,
                         "the core does model C/M16 with ApplyC")

    def test_operator_console_is_consul_0174_0175(self):
        """The banner console is the parallel Consul print (033 0174/0175).

        SIMH attaches tty25 as Consul 0 and prints through
        ``besm6_cpu.c: case 0174/0175 -> consul_print``.  ``033 0140`` is the
        separate 24-line telegraph register.  Both must stay, and the print
        path must raise the Consul DONE bits so the OS can drain its queue.
        """
        code = strip_comments((RTL / "besm6_native_io.sv").read_text(encoding="utf-8"))
        self.assertRegex(
            code,
            r"(?s)7'o174,\s*7'o175:\s*begin.*?consul_tx_we_q\s*<=\s*1'b1",
            "033 0174/0175 must drive the Consul print register (consul_tx_we)",
        )
        self.assertRegex(
            code,
            r"(?s)PRP_CONS1_DONE.*PRP_CONS2_DONE",
            "033 0174/0175 must raise the matching PRP DONE bit",
        )
        doc = (ROOT / "docs" / "os-dubna-native-soc.md").read_text(encoding="utf-8")
        for token in ("0174", "0175", "Consul", "0140"):
            self.assertIn(token, doc,
                          f"docs/os-dubna-native-soc.md must document {token}")


class NativeIoUnitTestIcarus(unittest.TestCase):
    def test_native_io_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_native_io_"))
        vvp_file = tmp / "tb_besm6_native_io.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_native_io",
             "-o", str(vvp_file),
             str(RTL / "besm6_native_io.sv"),
             str(TB / "besm6_native_io_tb.sv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertIn("TB_BESM6_NATIVE_IO PASS", run.stdout)
        self.assertNotIn("TB_BESM6_NATIVE_IO FAIL", run.stdout)
        self.assertNotIn("FAIL ", run.stdout)

    def test_timer_slow_clock_contract_tb(self):
        """GRP_TIMER every tick, GRP_SLOW_CLK every fourth (SIMH fast_clk)."""
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_timer_"))
        vvp_file = tmp / "besm6_timer_tb.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "besm6_timer_tb",
             "-o", str(vvp_file),
             str(RTL / "besm6_native_io.sv"),
             str(TB / "besm6_timer_tb.sv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertIn("TB_BESM6_TIMER PASS", run.stdout)
        self.assertNotIn("FAIL ", run.stdout)


if __name__ == "__main__":
    unittest.main()
