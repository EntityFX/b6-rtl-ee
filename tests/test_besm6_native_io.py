"""Checks for the native privileged-I/O platform (OS Dubna).

Two kinds of checks:

* source checks that ``besm6_native_io.sv`` is a synthesizable RTL block
  (no ``initial`` block, no ``$readmemh``) and that 032 is implemented as an
  alias of 033 through the ``ext32_en`` mode, not as a separate printer map;
* an Icarus Verilog run of ``sv/tb/besm6_native_io_tb.sv``.  The TB covers
  the drum worked example (control word 001420024), the disk two-step
  protocol, ГРП/МГРП and ПРП/МПРП semantics, READY/READY2, ОШМ, the timer,
  the TR1-TR7 panel inputs (including the pult-9 ``0140 1200`` boot word),
  the Consul path, the printer and both ext32 modes.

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


if __name__ == "__main__":
    unittest.main()
