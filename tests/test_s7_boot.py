"""S7: exact C#-locked MONSYS/Fortran boot on the block machine."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
from boot_probe import load_fixture  # noqa: E402
from microcode_block import decode_control_word  # noqa: E402


class S7BootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ.get("BESM6_FIXTURES_ROOT", SIM / "reports"))
        cls.fixture = root / "csharp-fortran"
        cls.reference_dir = root / "csharp-fortran-reference"
        if "BESM6_FIXTURES_ROOT" not in os.environ and (
                not cls.fixture.exists() or not cls.reference_dir.exists()):
            raise unittest.SkipTest("C# S7 fixtures not installed; see docs/monsys-bootstrap.md")
        cls.reference = json.loads(
            (cls.reference_dir / "reference.json").read_text(encoding="utf-8-sig"))
        cls.reference_memory = (
            cls.reference_dir / cls.reference["memory"]["file"]).read_bytes()
        machine, io = load_fixture(cls.fixture)
        step = 0
        while not machine.halted and step < 3_000_000:
            machine.step()
            step += 1
        cls.machine = machine
        cls.io = io
        cls.step = step
        cls.output = io.finish()
        cls.cpu = {
            "k": machine.fetch.k,
            "a": machine.a.value,
            "y": machine.y.value,
            "r": machine.mode,
            "c": machine.address.c,
            "applyC": machine.address.apply_c,
            "rightHalf": bool(machine.fetch.half),
            "m": [machine.address.get_m(i) for i in range(16)],
        }

    def test_guest_boot_reaches_stop_without_unhandled_extracodes(self):
        self.assertTrue(self.machine.halted, "BlockMachine did not reach STOP")
        self.assertEqual(self.io.unhandled, ())
        self.assertGreater(self.step, 1_000_000)
        self.assertEqual(self.machine.trace[-1].name, "*74")
        # The output comes from executing the guest code through BlockIo/E64;
        # no host routine injects the Fortran result.
        names = {result.name for result in self.machine.trace}
        self.assertIn("*64", names)
        self.assertIn("*70", names)

    def test_final_cpu_matches_csharp_exactly(self):
        for key in ("k", "a", "y", "r", "c", "applyC", "rightHalf"):
            with self.subTest(key=key):
                self.assertEqual(self.cpu[key], self.reference["cpu"][key])
        for index in range(16):
            with self.subTest(index=index):
                self.assertEqual(self.cpu["m"][index],
                                 self.reference["cpu"]["m"][index])

    def test_all_32768_memory_words_match_csharp(self):
        for address in range(self.reference["memory"]["words"]):
            with self.subTest(address=address):
                expected = int.from_bytes(
                    self.reference_memory[address * 6:address * 6 + 6], "big")
                actual = self.machine.memory.read_math(address)
                self.assertEqual(actual, expected)

    def test_full_output_matches_csharp_and_ends_with_fortran_result(self):
        self.assertEqual(self.output, self.reference["output"])
        self.assertTrue(self.output.endswith("\n≠\nHELLO, WORLD!\n"))

    def test_exact_boot_used_the_integrated_hardware_blocks(self):
        machine = self.machine
        self.assertIsNotNone(machine.hardware_blocks)
        self.assertIs(machine.decode_block.registers, machine.address.registers)
        self.assertIs(machine.supervisor_block.registers, machine.address.registers)
        self.assertIs(machine.pipeline_block.registers, machine.address.registers)
        self.assertIs(machine.microcode_block.registers, machine.address.registers)
        self.assertIs(machine.uvu_block.registers, machine.address.registers)
        # PR holds the half that the decode ROM actually issued last (*74).
        self.assertEqual(
            machine.decode_block.decode(machine.decode_block._pr.value).name, "*74")
        self.assertEqual(machine.supervisor_block.rounding_mode, machine.mode)
        # UCOMMAND observes that same *74 step; the project sequencer never
        # grants real pulses, so it stays in IDLE even after 1.3M instructions.
        word = decode_control_word(machine.microcode_block.read_control_word())
        self.assertEqual(word["opcode_index"],
                         machine.decode_block.table.index_of("*74"))
        self.assertEqual(word["stage"], 0)
        self.assertEqual(word["next_stage"], 0)
        self.assertIn("rpk", word["strobes"])
        self.assertNotIn("pvr", word["strobes"])
        self.assertEqual(machine.microcode_block.stage, 0)
        # The УВУ model observed the same stream but never replaced the hosted
        # service: E70 words were decoded and the final *74 was recorded.
        self.assertEqual(machine.uvu_block.observations[-1].name, "*74")
        transfers = [item.transfer for item in machine.uvu_block.observations
                     if item.name == "*70"]
        self.assertTrue(transfers)
        self.assertTrue(all(item is not None for item in transfers))
        # STOP is a serial observation point: all accepted stores are published.
        self.assertTrue(machine.pipeline_block.brz_has_space())


if __name__ == "__main__":
    unittest.main()
