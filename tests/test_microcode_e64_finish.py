"""Phase 1 pilot: assemble and A/B-test the E64 finish/flush microcode.

Checks that the committed .hex/.json are exactly what the Phase 0 assembler
produces for archive/microcode/programs/e64_finish.micro, then compiles and runs
archive/microcode/tb/besm6_e64_finish_ab_tb.sv against the hardwired reference
(besm6_e64_finish_ref) and the microcoded implementation
(besm6_e64_finish_uc, sequencer + adapter + ROM).

Icarus is optional: if it is not installed the RTL part is skipped, and the
assembler/artifact part still runs.  This test deliberately does not run the
rest of the repository suite.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ASM_PATH = ROOT / "archive" / "microcode" / "asm" / "microcode_asm.py"
PROG = ROOT / "archive" / "microcode" / "programs" / "e64_finish.micro"
HEX = ROOT / "archive" / "microcode" / "programs" / "e64_finish.hex"
SYMBOLS = ROOT / "archive" / "microcode" / "programs" / "e64_finish.json"
SEQ_RTL = ROOT / "archive" / "microcode" / "rtl" / "besm6_microsequencer.sv"
REF_RTL = ROOT / "archive" / "microcode" / "rtl" / "besm6_e64_finish_ref.sv"
UC_RTL = ROOT / "archive" / "microcode" / "rtl" / "besm6_e64_finish_uc.sv"
TB = ROOT / "archive" / "microcode" / "tb" / "besm6_e64_finish_ab_tb.sv"

try:
    from tools.rtl_sim import locate_simulator
except Exception:  # pragma: no cover - defensive for odd import paths
    locate_simulator = None


def load_assembler():
    spec = importlib.util.spec_from_file_location("microcode_asm", ASM_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


asm = load_assembler()


class MicrocodeE64Finish(unittest.TestCase):
    def test_committed_hex_and_symbols_match_assembler(self):
        assembly = asm.assemble_file(PROG)
        self.assertEqual(len(assembly.words), 33)
        self.assertEqual(assembly.entry, "start")
        self.assertEqual(assembly.entry_pc, 0)

        expected_hex = "".join(f"{word:016x}\n" for word in assembly.words)
        self.assertEqual(HEX.read_text(encoding="utf-8"), expected_hex)

        payload = json.loads(SYMBOLS.read_text(encoding="utf-8"))
        expected = assembly.symbol_map()
        self.assertEqual(payload["entry"], expected["entry"])
        self.assertEqual(payload["entry_pc"], expected["entry_pc"])
        self.assertEqual(payload["words"], expected["words"])
        self.assertEqual(payload["symbols"], expected["symbols"])

        self.assertEqual(payload["symbols"]["start"], 0)
        self.assertEqual(payload["symbols"]["flush_sep"], 3)
        self.assertEqual(payload["symbols"]["flush_chars"], 15)
        self.assertEqual(payload["symbols"]["final"], 31)

        lines = HEX.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 33)
        self.assertTrue(all(len(line) == 16 for line in lines))

        # The TB and UC defaults must agree with the assembled image length.
        self.assertIn("localparam int ROM_WORDS = 33;",
                      TB.read_text(encoding="utf-8"))
        self.assertRegex(
            UC_RTL.read_text(encoding="utf-8"),
            r"parameter int unsigned ROM_WORDS\s*=\s*33,",
        )

    def test_ab_tb_passes(self):
        sim = locate_simulator() if locate_simulator is not None else None
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim

        with tempfile.TemporaryDirectory(prefix="besm6_e64_finish_") as tmp:
            out = Path(tmp) / "e64_finish_ab.vvp"
            compiled = subprocess.run(
                [
                    str(iverilog), "-g2012",
                    "-s", "besm6_e64_finish_ab_tb",
                    "-o", str(out),
                    str(SEQ_RTL), str(REF_RTL), str(UC_RTL), str(TB),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(
                compiled.returncode, 0,
                compiled.stdout + compiled.stderr,
            )
            run = subprocess.run(
                [str(vvp), str(out)],
                cwd=ROOT,  # ROM_FILE is relative to the repository root
                capture_output=True,
                text=True,
                timeout=20,
            )

        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("E64_FINISH_AB_TB PASS", output)
        self.assertNotIn("FAIL", output)
        self.assertIn("CASE pending_basic chars=3 skip=0 lc=0", output)
        self.assertIn("CASE pending_resume chars=3 skip=1 lc=0", output)
        self.assertIn("CASE idle_empty chars=0 skip=0 lc=0", output)
        # Dirty but empty line: flush sets skip=1 and FINAL2 preserves it.
        self.assertIn("CASE empty_dirty_line chars=0 skip=1 lc=0", output)
        # No-emit path preserves an existing debt (FINAL2 else branch).
        self.assertIn("CASE debt_preserved chars=0 skip=5 lc=0", output)
        # skip_field is overwritten by FINAL2 when there is no pending line.
        self.assertIn("CASE skip_field_overwritten chars=1 skip=0 lc=0", output)
        # Negative separator debt emits exactly one 0xFD before the line.
        self.assertIn("CASE debt_negative chars=4 skip=0 lc=0", output)
        # Dead sink must fault on both sides, not hang.
        self.assertIn(
            "CASE sink_timeout timeout ref_fault=1 uc_fault=1", output
        )

        cases = re.findall(r"^CASE (\S+) .* (PASS|CHECK)$", output, re.M)
        self.assertEqual(len(cases), 46, output)
        self.assertTrue(all(verdict == "PASS" for _, verdict in cases), output)
        self.assertEqual(
            len(re.findall(r"^RANDOM case=", output, re.M)), 30, output
        )

        # Latency may differ; it must be reported and must not be negative.
        deltas = [
            int(delta)
            for delta in re.findall(r"ref_cyc=\d+ uc_cyc=\d+ delta=(-?\d+)", output)
        ]
        self.assertEqual(len(deltas), 46, output)
        self.assertTrue(all(delta >= 0 for delta in deltas), output)


if __name__ == "__main__":
    unittest.main()
