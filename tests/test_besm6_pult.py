"""Checks for the operator panel and hardwired pult program 9.

The source checks pin the exact ROM literals and the documented switch-register
defaults.  The Icarus run of ``sv/tb/besm6_pult_tb.sv`` checks the TR1..TR7
read mux at physical addresses 1..7, the request latch, the program-9 ROM and
its panel overlay, the ROM start interface, and the optional page-load
sequencer at 32 and 35 pages.  The simulation test is skipped when Icarus is
absent, like the other RTL simulation tests.
"""
from __future__ import annotations

import re
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.rtl_paths import RtlRoot
from tests.test_besm6_service_fabric import find_iverilog

ROOT = Path(__file__).resolve().parents[1]
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

PULT = RTL / "besm6_pult.sv"
TB_FILE = TB / "besm6_pult_tb.sv"

# Low 48 bits of the SIMH pult[9] literals (BESM6/besm6_mmu.c) plus word 6.
# Word 6 is 0000000000010004 in besm6/simh; upstream simh/simh has ...10001,
# which cannot advance the drum zone (see docs/pult.md).
ROM_WORDS = {
    0: 0x00000000007E,  # 0176 hardwired-word mask
    1: 0x1A7FE1008007,  # VTM -31(1), XTA 7
    2: 0x01B0022A6000,  # EXT 2, VTM 60000(2)
    3: 0x0200002F8003,  # ATI, VLM 3(2)
    4: 0x00B0061F8002,  # ARX 6, VLM 2(1)
    5: 0x0D80010C0005,  # STOP 1, UJ 5
    6: 0x000000001004,  # =10004: +1 memory page, +1 drum zone
}

# BUILD/boot_dubna-25.b6 (drum 25 boot).
SWITCH_DEFAULTS = {
    1: 0o2000000040000364,
    2: 0o0730000000000001,
    3: 0,
    4: 0o0000000077777777,
    5: 0o0000000100000000,
    6: 0o7417777700000160,
    7: 0o0000000001401200,
}


def expected_hex(value: int) -> str:
    assert 0 <= value < 1 << 48
    return f"48'h{value:012X}"


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


class PultSource(unittest.TestCase):
    def test_sources_exist(self):
        self.assertTrue(PULT.is_file(), f"missing RTL source: {PULT.name}")
        self.assertTrue(TB_FILE.is_file(), f"missing testbench: {TB_FILE.name}")

    def test_no_initial_or_readmem(self):
        code = strip_comments(PULT.read_text(encoding="utf-8"))
        self.assertNotRegex(code, r"\binitial\b",
                            f"{PULT.name} contains an initial block")
        self.assertNotIn("$readmemh", code)
        self.assertNotIn("$readmemb", code)

    def test_no_plusargs(self):
        code = strip_comments(PULT.read_text(encoding="utf-8"))
        self.assertNotIn("$value$plusargs", code)
        self.assertNotIn("$test$plusargs", code)

    def test_module_and_ports(self):
        code = PULT.read_text(encoding="utf-8")
        self.assertRegex(code, r"\bmodule\s+besm6_pult\b")
        for port in (
            "tr1_o", "tr7_o", "panel_addr_i", "panel_rdata_o", "panel_hit_o",
            "panel1_o", "panel7_o", "req_button_i", "panel_req_o",
            "program_i", "boot_start_i", "boot_k_o", "boot_h_o", "boot_go_o",
            "rom_addr_i", "rom_rdata_o", "rom_hit_o",
            "seq_start_i", "seq_busy_o", "seq_done_o", "seq_jump_o",
            "seq_media_req_o", "seq_media_zone_o", "seq_media_word_o",
            "seq_media_rdata_i", "seq_media_ready_i",
            "seq_mem_we_o", "seq_mem_addr_o", "seq_mem_wdata_o",
            "seq_mem_ready_i",
        ):
            self.assertIn(port, code, f"missing port {port}")

    def test_switch_defaults_present(self):
        code = PULT.read_text(encoding="utf-8")
        for value in SWITCH_DEFAULTS.values():
            literal = f"48'o{value:016o}"
            self.assertIn(literal, code, f"missing switch default {literal}")

    def test_rom_literals_present(self):
        code = PULT.read_text(encoding="utf-8").upper()
        # Word 1 is built from its VTM and XTA halves, so check the parts.
        self.assertIn("24'H1A0000", code)
        self.assertIn("24'H008007", code)
        for index in (0, 2, 3, 4, 5, 6):
            literal = expected_hex(ROM_WORDS[index]).upper()
            self.assertIn(literal, code,
                          f"missing ROM word {index} ({literal})")

    def test_pages_parameter(self):
        code = PULT.read_text(encoding="utf-8")
        self.assertRegex(code, r"parameter\s+int\s+unsigned\s+PAGES\s*=\s*32")
        self.assertIn("35", code,
                      "the 35-page experiment should be documented in the source")


class PultIcarus(unittest.TestCase):
    def test_pult_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_pult_"))
        vvp_file = tmp / "tb_besm6_pult.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_pult",
             "-o", str(vvp_file), str(PULT), str(TB_FILE)],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
        self.assertIn("TB_BESM6_PULT PASS", run.stdout)
        self.assertNotIn("PULT FAIL", run.stdout)


if __name__ == "__main__":
    unittest.main()
