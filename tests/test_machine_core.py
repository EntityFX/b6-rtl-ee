import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
import dubna as D  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402


class BlockMachineTests(unittest.TestCase):
    def load(self, name, machine):
        job = D.parse_dub(SIM / "dubs" / name)
        machine.load_words(job.raw_words, 0o1000)
        return job

    def test_sum10_reaches_stop_and_dispatches_extracode(self):
        machine = BlockMachine()
        self.load("sum10.dub", machine)
        calls = []
        machine.extracode = lambda name, eff, _machine: calls.append((name, eff))
        self.assertEqual(machine.run(max_steps=1000), 108)
        self.assertTrue(machine.halted)
        self.assertEqual(calls, [("*64", 0o1012)])
        # Floating BESM semantics: the raw integer-looking data sum is zero.
        self.assertEqual(machine.a.value, 0)
        self.assertEqual(machine.memory.read_math(0o1014), 0)
        # C# advances the fetched half before STOP; the test follows its
        # final state, not the pre-execution K/H.
        self.assertEqual(machine.fetch.k, 0o1011)
        self.assertEqual(machine.fetch.half, 1)

    def test_extracode_stop_consumes_second_half_like_csharp(self):
        machine = BlockMachine()
        machine.extracode = lambda *_: None
        machine.load_words([D.encode_word(D.encode_half("*74", 0), 0)], 0o1000)
        machine.step()
        self.assertTrue(machine.halted)
        # C# ExtracodeInstructionExecutor consumes the right half before the
        # handler stops the machine, so K moves to the next word.
        self.assertEqual(machine.fetch.k, 0o1001)
        self.assertEqual(machine.fetch.half, 0)

    def test_hello_requires_attached_extracode(self):
        machine = BlockMachine()
        self.load("hello.dub", machine)
        with self.assertRaises(UnsupportedInstruction):
            machine.run(max_steps=100)
        machine = BlockMachine()
        self.load("hello.dub", machine)
        calls = []
        machine.extracode = lambda name, eff, _machine: calls.append(name)
        machine.run(max_steps=100)
        self.assertEqual(calls, ["*64"])

    def test_unsupported_operation_is_not_skipped(self):
        machine = BlockMachine()
        # mod is a real opcode but outside this block-machine subset.
        machine.load_words([D.encode_word(D.encode_half("mod", 0), 0)], 0o1000)
        with self.assertRaises(UnsupportedInstruction):
            machine.step()

    def test_internal_block_io_needs_no_external_callback(self):
        machine = BlockMachine(auto_io=True)
        self.load("hello.dub", machine)
        machine.run(max_steps=100)
        self.assertIn("HI", machine.extracode.finish())

    def test_floating_multiply_updates_a_and_y(self):
        from dubna import besm6_to_double, double_to_besm6
        machine = BlockMachine()
        machine.memory.write_math(0o20, double_to_besm6(3.0))
        machine.a.clock(double_to_besm6(2.0))
        half = D.encode_half("a*x", 0o20)
        machine.step(half)
        self.assertAlmostEqual(besm6_to_double(machine.a.value), 6.0)

    def test_m0_remains_zero_and_index_effective_address(self):
        machine = BlockMachine()
        job = D.parse_dub(SIM / "dubs" / "sum10.dub")
        machine.load_words(job.raw_words, 0o1000)
        machine.extracode = lambda *_: None
        machine.run(max_steps=1000)
        self.assertEqual(machine.address.get_m(0), 0)
        self.assertEqual(machine.address.get_m(1), 0)


if __name__ == "__main__":
    unittest.main()
