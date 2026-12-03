"""Pure-Python tests for archive/microcode/asm/microcode_asm.py.

No Icarus or C# dependency.  These tests pin the Phase 0 instruction
encoding, the E64 example, label handling and the user-facing error cases.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ASM_PATH = ROOT / "archive" / "microcode" / "asm" / "microcode_asm.py"
EXAMPLE = ROOT / "archive" / "microcode" / "examples" / "e64_print.micro"


def load_assembler():
    spec = importlib.util.spec_from_file_location("microcode_asm", ASM_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


asm = load_assembler()


def field(word: int, shift: int, width: int) -> int:
    return (word >> shift) & ((1 << width) - 1)


def fields(word: int) -> dict[str, int]:
    return {
        "op": field(word, 60, 4),
        "cond": field(word, 57, 3),
        "next": field(word, 45, 12),
        "dst": field(word, 41, 4),
        "src_a": field(word, 37, 4),
        "src_b": field(word, 33, 4),
        "imm": field(word, 17, 16),
        "service": field(word, 10, 7),
        "flags": field(word, 0, 10),
    }


class MicrocodeAsmTests(unittest.TestCase):
    def assert_asm_error(
        self,
        text: str,
        needle: str,
        line: int,
        source: str = "unit.micro",
    ) -> None:
        with self.assertRaises(asm.AsmError) as ctx:
            asm.assemble_text(text, source)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        self.assertIn(f"{source}:{line}:", message)

    def test_example_assembles_with_expected_fields(self):
        assembly = asm.assemble_file(EXAMPLE)
        self.assertEqual(len(assembly.words), 11)
        self.assertEqual(assembly.entry, "start")
        self.assertEqual(assembly.entry_pc, 0)
        self.assertEqual(
            assembly.symbols,
            {
                "start": 0,
                "flush": 2,
                "next_record": 5,
                "bad": 9,
                "finish": 10,
            },
        )

        # 0: BRANCH.nzero flush
        self.assertEqual(
            fields(assembly.words[0]),
            {
                "op": 7, "cond": 2, "next": 2,
                "dst": 0, "src_a": 0, "src_b": 0,
                "imm": 0, "service": 0, "flags": 0,
            },
        )
        # 2: SERVICE 64, r0, r1, r2
        service = fields(assembly.words[2])
        self.assertEqual(service["op"], 5)
        self.assertEqual(service["service"], 64)
        self.assertEqual(service["dst"], 0)
        self.assertEqual(service["src_a"], 1)
        self.assertEqual(service["src_b"], 2)
        # 3: WAIT.done
        self.assertEqual(fields(assembly.words[3])["op"], 6)
        self.assertEqual(fields(assembly.words[3])["cond"], 5)
        # 4: BRANCH.error bad
        self.assertEqual(fields(assembly.words[4])["cond"], 6)
        self.assertEqual(fields(assembly.words[4])["next"], 9)
        # 5: ALU r1, r1, #1
        alu = fields(assembly.words[5])
        self.assertEqual((alu["op"], alu["dst"], alu["src_a"], alu["imm"]),
                         (2, 1, 1, 1))
        self.assertEqual(alu["src_b"], 0)
        # 7: BRANCH.zero finish
        self.assertEqual(fields(assembly.words[7])["cond"], 1)
        self.assertEqual(fields(assembly.words[7])["next"], 10)
        # 8: BRANCH.always start
        self.assertEqual(fields(assembly.words[8])["next"], 0)
        # 9: TRAP, 10: HALT
        self.assertEqual(fields(assembly.words[9])["op"], 11)
        self.assertEqual(fields(assembly.words[10])["op"], 10)

        for word in assembly.words:
            self.assertGreaterEqual(word, 0)
            self.assertLess(word, 1 << 64)

    def test_hex_output_and_symbol_json(self):
        assembly = asm.assemble_file(EXAMPLE)
        with tempfile.TemporaryDirectory(prefix="microcode_asm_") as tmp:
            hex_path = Path(tmp) / "e64.hex"
            json_path = Path(tmp) / "e64.json"
            asm.write_hex(assembly, hex_path)
            asm.write_symbols(assembly, json_path)

            lines = hex_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(assembly.words))
            self.assertTrue(all(len(line) == 16 for line in lines))
            self.assertEqual(int(lines[0], 16), assembly.words[0])
            self.assertEqual(lines[0], f"{assembly.words[0]:016x}")

            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["entry"], "start")
            self.assertEqual(payload["entry_pc"], 0)
            self.assertEqual(payload["words"], 11)
            self.assertEqual(payload["symbols"]["flush"], 2)
            self.assertEqual(payload["symbols"]["finish"], 10)

    def test_cli_writes_hex_and_symbols(self):
        with tempfile.TemporaryDirectory(prefix="microcode_cli_") as tmp:
            hex_path = Path(tmp) / "out.hex"
            json_path = Path(tmp) / "out.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                rc = asm.main([
                    str(EXAMPLE),
                    "-o", str(hex_path),
                    "--symbols", str(json_path),
                ])
            self.assertEqual(rc, 0)
            self.assertIn("11 words", stdout.getvalue())
            self.assertTrue(hex_path.is_file())
            self.assertTrue(json_path.is_file())

    def test_org_pads_with_zero_words(self):
        assembly = asm.assemble_text(
            ".entry start\n.org 3\nstart: HALT\n",
            "org.micro",
        )
        self.assertEqual(len(assembly.words), 4)
        self.assertEqual(assembly.words[:3], [0, 0, 0])
        self.assertEqual(fields(assembly.words[3])["op"], 10)
        self.assertEqual(assembly.entry_pc, 3)

    def test_duplicate_label(self):
        self.assert_asm_error(
            "one: NOP\ntwo: NOP\none: HALT\n",
            "duplicate label",
            3,
        )

    def test_undefined_label_in_branch(self):
        self.assert_asm_error(
            ".entry start\nstart: BRANCH always, nowhere\n",
            "undefined label",
            2,
        )

    def test_undefined_entry_label(self):
        self.assert_asm_error(
            ".entry missing\nstart: HALT\n",
            "undefined .entry label",
            1,
        )

    def test_register_out_of_range(self):
        self.assert_asm_error("MOVE r16, r0\n", "register out of range", 1)

    def test_immediate_out_of_range(self):
        self.assert_asm_error("MOVE r0, #70000\n", "immediate out of range", 1)

    def test_service_out_of_range(self):
        self.assert_asm_error(
            "SERVICE 128, r0, r0, r0\n",
            "service out of range",
            1,
        )

    def test_unknown_mnemonic(self):
        self.assert_asm_error("FROB r0\n", "unknown mnemonic", 1)

    def test_unknown_condition(self):
        self.assert_asm_error(
            ".entry start\nstart: BRANCH maybe, start\n",
            "unknown condition",
            2,
        )

    def test_operand_count(self):
        self.assert_asm_error("MOVE r0\n", "expects 2 operand", 1)

    def test_org_cannot_move_backwards(self):
        self.assert_asm_error(
            "NOP\n.org 0\n",
            ".org cannot move backwards",
            2,
        )


if __name__ == "__main__":
    unittest.main()
