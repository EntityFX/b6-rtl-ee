"""Checks for the synthesizable MONSYS bootstrap ROM/loader.

Source checks make sure the constant image is built without ``initial`` blocks,
``$readmemh``/``$readmemb`` or plusargs, and that every expected word is present
as a literal.  The Icarus run of ``sv/tb/tb_besm6_boot.sv`` reads all 12 loader
words and all 9 table words bit-exact, checks the reset vector (K = 1032, H = 0),
the read-port miss behaviour, the combinational overlay port and the 12 + 9 word
copy loader both at full speed and under backpressure.  The simulation test is
skipped when Icarus is absent, like the other RTL simulation tests.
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

ROM = RTL / "besm6_boot_rom.sv"
TB_FILE = TB / "tb_besm6_boot.sv"

# MONSYS bootstrap image: docs/monsys.md and
# Besm6.Runtime.Loading.MonsysBootstrapper.Boot().
LOADER_WORDS = {
    1032: 0x1A7FFB038602,
    1033: 0x0080FF000608,
    1034: 0x0080F3000040,
    1035: 0xFA5701090000,
    1036: 0x138608090000,
    1037: 0x1F840C02200F,
    1038: 0x0001CE0381CF,
    1039: 0x00800F02000E,
    1040: 0xE0000200B601,
    1041: 0x00000F008600,
    1042: 0xE00000DA03BB,
    1043: 0xFC0000090000,
}

TABLE_WORDS = {
    1536: 183533445462124,
    1537: 8,
    1538: 141562122145921,
    1539: 65536,
    1540: 824633790471,
    1541: 69632,
    1542: 824633790472,
    1543: 69633,
    1544: 824633790493,
}

ALL_WORDS = {**LOADER_WORDS, **TABLE_WORDS}


def expected_hex(value: int) -> str:
    assert 0 <= value < 1 << 48
    return f"48'h{value:012X}"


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


class BootRomSource(unittest.TestCase):
    def test_sources_exist(self):
        self.assertTrue(ROM.is_file(), f"missing RTL source: {ROM.name}")
        self.assertTrue(TB_FILE.is_file(), f"missing testbench: {TB_FILE.name}")

    def test_no_initial_or_readmem(self):
        code = strip_comments(ROM.read_text(encoding="utf-8"))
        self.assertNotRegex(code, r"\binitial\b",
                            f"{ROM.name} contains an initial block")
        self.assertNotIn("$readmemh", code, f"{ROM.name} contains $readmemh")
        self.assertNotIn("$readmemb", code, f"{ROM.name} contains $readmemb")

    def test_no_plusargs(self):
        code = strip_comments(ROM.read_text(encoding="utf-8"))
        self.assertNotIn("$value$plusargs", code,
                         f"{ROM.name} contains $value$plusargs")
        self.assertNotIn("$test$plusargs", code,
                         f"{ROM.name} contains $test$plusargs")

    def test_module_and_ports(self):
        code = ROM.read_text(encoding="utf-8")
        self.assertRegex(code, r"\bmodule\s+besm6_boot_rom\b")
        for port in ("rd_req_i", "rd_addr_i", "rd_ready_o", "rd_rdata_o",
                     "rd_hit_o", "reset_k_o", "reset_h_o", "ov_addr_i",
                     "ov_rdata_o", "ov_hit_o", "copy_start_i", "copy_busy_o",
                     "copy_done_o", "copy_valid_o", "copy_addr_o",
                     "copy_wdata_o", "copy_ready_i"):
            self.assertIn(port, code, f"missing port {port}")

    def test_all_words_present(self):
        code = ROM.read_text(encoding="utf-8").upper()
        for addr, value in ALL_WORDS.items():
            literal = expected_hex(value).upper()
            self.assertIn(literal, code,
                          f"word for address {addr} ({literal}) missing")
        self.assertIn("1032", code, "reset vector 1032 missing")
        self.assertIn("1536", code, "table base 1536 missing")

    def test_table_words_match_decimal_reference(self):
        # Guard the decimal->hex conversion used by the RTL/TB against typos
        # by round-tripping through the literal form.
        for addr, value in TABLE_WORDS.items():
            self.assertEqual(int(expected_hex(value)[4:], 16), value,
                             f"table conversion mismatch at {addr}")


class BootRomIcarus(unittest.TestCase):
    def test_boot_rom_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_boot_"))
        vvp_file = tmp / "tb_besm6_boot.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_boot",
             "-o", str(vvp_file),
             str(ROM),
             str(TB_FILE)],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertIn("TB_BESM6_BOOT PASS", run.stdout)
        self.assertNotIn("TB_BESM6_BOOT FAIL", run.stdout)
        self.assertNotIn("BOOT_FAIL", run.stdout)


if __name__ == "__main__":
    unittest.main()
