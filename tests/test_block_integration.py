"""The hardware blocks are on the real BlockMachine path, not beside it."""
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))
import dubna as D  # noqa: E402
from decode_block import DecodeBlock  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from microcode_block import MicrocodeBlock, decode_control_word  # noqa: E402
from uvu_block import UvuBlock  # noqa: E402


class BlockIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()

    def test_all_blocks_share_one_register_bank(self):
        machine = self.machine
        bank = machine.address.registers
        self.assertIs(machine.decode_block.registers, bank)
        self.assertIs(machine.supervisor_block.registers, bank)
        self.assertIs(machine.pipeline_block.registers, bank)
        self.assertIs(machine.microcode_block.registers, bank)
        self.assertIs(machine.memory_buffers.registers, bank)
        self.assertIs(machine.memory.mapping.registers, bank)
        self.assertIs(machine.uvu_block.registers, bank)
        self.assertEqual(bank.register("R").bits, 6)
        self.assertEqual(bank.register("BRZ", 7).bits, 50)
        self.assertEqual(bank.register("RZ").bits, 32)
        self.assertEqual(bank.register("RP", 31).bits, 5)
        self.assertEqual(bank.register("BRCH", 3).bits, 50)
        self.assertEqual(bank.register("BRS", 3).bits, 50)
        self.assertEqual(bank.register("BAS", 3).bits, 15)
        self.assertEqual(bank.register("VR").bits, 48)
        self.assertEqual(bank.register("IRQ_MASK").bits, 48)
        # A/Y and K/H must be the canonical cells, not private copies.
        self.assertIs(machine.a, bank.register("A"))
        self.assertIs(machine.y, bank.register("Y"))
        self.assertIs(machine.fetch._k_cell, bank.register("K"))
        self.assertIs(machine.fetch._h_cell, bank.register("H"))

    def test_decode_rom_is_consulted_on_every_step(self):
        class SpyDecode(DecodeBlock):
            def __init__(self, block):
                super().__init__(bank=block.registers)
                self.halves = []

            def decode(self, half=None, latch=False):
                self.halves.append(half if half is not None else self._rr.value)
                return super().decode(half, latch)

        machine = self.machine
        spy = SpyDecode(machine.decode_block)
        machine.decode_block = spy
        machine.fetch.branch(0o1000)
        half = D.encode_half("vjm", 0o2000, 3)
        machine.step(half)
        self.assertEqual(spy.halves, [half])
        self.assertEqual(spy._pr.value, half)
        self.assertEqual(machine.address.get_m(3), 0o1001)

    def test_mode_r_is_owned_by_supervisor_cell(self):
        machine = self.machine
        machine.mode = 0o17
        self.assertEqual(machine.supervisor_block.rounding_mode, 0o17)
        self.assertEqual(machine.address.registers.register("R").value, 0o17)
        machine.mode = 0o77
        self.assertEqual(machine.mode, 0o77)
        machine.step(D.encode_half("ntr", 0o10))
        self.assertEqual(machine.mode, 0o10)

    def test_stores_stay_in_brz_until_publication(self):
        machine = self.machine
        machine.write(0o100, 0o777)
        self.assertEqual(machine.memory.read_math(0o100), 0)
        self.assertEqual(machine.read(0o100), 0o777)
        self.assertEqual(len(machine.pipeline_block._recency), 1)
        self.assertEqual(machine.flush_buffered_writes(), 1)
        self.assertEqual(machine.memory.read_math(0o100), 0o777)
        self.assertEqual(len(machine.pipeline_block._recency), 0)

    def test_full_brz_publishes_oldest_and_keeps_new_value(self):
        machine = self.machine
        for address in range(0o100, 0o110):
            machine.write(address, address)
        # A read would touch recency, so publication order is checked by the
        # ninth store, which must free the oldest slot without a read.
        machine.write(0o110, 0o110)
        self.assertEqual(machine.memory.read_math(0o100), 0o100)
        self.assertEqual(machine.read(0o110), 0o110)
        self.assertEqual(len(machine.pipeline_block._recency), 8)

    def test_stop_flushes_buffered_stores(self):
        machine = self.machine
        machine.load_words([
            D.encode_word(D.encode_half("xta", 0o30), 0),
            D.encode_word(D.encode_half("atx", 0o40), D.encode_half("stop", 0)),
        ], 0o1000)
        machine.memory.write_math(0o30, 0o123)
        machine.run(max_steps=20)
        self.assertEqual(machine.memory.read_math(0o40), 0o123)

    def test_hosted_extracode_barrier_publishes_before_raw_io(self):
        machine = self.machine
        seen = []
        machine.extracode = lambda name, eff, m: seen.append(
            m.memory.read_math(0o100))
        machine.write(0o100, 0o456)
        machine.step(D.encode_half("*64", 0o100))
        self.assertEqual(seen, [0o456])

    def test_microcode_is_consulted_on_every_integrated_step(self):
        class SpyMicrocode(MicrocodeBlock):
            def __init__(self, block):
                super().__init__(bank=block.registers)
                self.observed = []

            def observe(self, opcode_index, kind="unknown"):
                self.observed.append((opcode_index, kind))
                return super().observe(opcode_index, kind)

        machine = self.machine
        spy = SpyMicrocode(machine.microcode_block)
        machine.microcode_block = spy
        machine.hardware_blocks = (machine.decode_block, machine.supervisor_block,
                                   machine.pipeline_block, spy)
        machine.fetch.branch(0o1000)
        machine.step(D.encode_half("vjm", 0o2000, 3))
        machine.step(D.encode_half("ntr", 0o10))
        expected = machine.decode_block.table.index_of("vjm")
        self.assertEqual(len(spy.observed), 2)
        self.assertEqual(spy.observed[0], (expected, "control"))
        self.assertEqual(spy.observed[1][1], "control")

    def test_microcode_observation_does_not_become_a_second_executor(self):
        machine = self.machine
        machine.fetch.branch(0o1000)
        machine.step(D.encode_half("vjm", 0o2000, 3))
        fields = decode_control_word(machine.microcode_block.read_control_word())
        self.assertEqual(fields["opcode_index"],
                         machine.decode_block.table.index_of("vjm"))
        self.assertEqual(machine.microcode_block.stage, 0)
        self.assertEqual(machine.address.get_m(3), 0o1001)

    def test_uvu_observes_extracodes_without_driving_a_device(self):
        class SpyUvu(UvuBlock):
            def __init__(self, block):
                super().__init__(bank=block.registers)
                self.seen = []

            def observe(self, name, eff, control=None, control_address=None):
                self.seen.append((name, eff))
                return super().observe(name, eff, control, control_address)

        machine = self.machine
        spy = SpyUvu(machine.uvu_block)
        machine.uvu_block = spy
        machine.hardware_blocks = (*machine.hardware_blocks[:-1], spy)
        machine.extracode = lambda name, eff, cpu: None
        machine.memory.write_math(0o100, 0o777)
        machine.step(D.encode_half("*64", 0o100))
        machine.step(D.encode_half("*70", 0o200))
        self.assertEqual([name for name, _ in spy.seen], ["*64", "*70"])
        self.assertEqual(spy.seen[0][1], 0o100)
        self.assertEqual(machine.memory.read_math(0o100), 0o777)
        self.assertEqual(machine.address.registers.register("PRP").value, 0)
        self.assertEqual(machine.a.value, 0)

    def test_larger_observe_modules_are_opt_in_and_share_one_bank(self):
        self.assertIsNone(self.machine.observe_modules)
        machine = BlockMachine(observe_modules=True)
        modules = machine.observe_modules
        bank = machine.address.registers
        self.assertEqual(set(modules), {
            "control_store", "control_store_equivalence", "instruction_event",
            "instruction_event_equivalence", "protection",
            "protection_equivalence", "memory_subsystem",
            "memory_subsystem_equivalence", "mass_storage",
        })
        self.assertIs(modules["instruction_event"].bank, bank)
        self.assertIs(modules["instruction_event_equivalence"].bank, bank)
        self.assertIs(modules["protection"].registers, bank)
        self.assertIs(modules["protection_equivalence"].bank, bank)
        self.assertIs(modules["memory_subsystem"].registers, bank)
        self.assertIs(modules["memory_subsystem_equivalence"].subsystem,
                      modules["memory_subsystem"])
        self.assertIs(modules["mass_storage"].adapter.uvu_block.registers, bank)
        self.assertEqual(modules["control_store"].report()["entries"], 320)
        self.assertIs(modules["control_store_equivalence"].store,
                      modules["control_store"])
        equivalence = modules["control_store_equivalence"].report()
        self.assertEqual(0, equivalence["mismatch_count"])
        self.assertEqual(320, equivalence["entries"])
        self.assertEqual("unknown", equivalence["timing_status"])
        self.assertIs(equivalence["verified"], False)
        protection = modules["protection_equivalence"].run()
        self.assertEqual(0, protection["mismatch_count"])
        self.assertGreater(protection["cases"], 0)
        self.assertEqual("unknown", protection["timing_status"])
        instruction = modules["instruction_event_equivalence"].run_scenarios()
        self.assertEqual(0, instruction["mismatch_count"])
        self.assertGreater(instruction["compared"], 0)
        self.assertEqual("unknown", instruction["timing_status"])
        self.assertIs(machine.attach_observe_modules(), modules)

    def test_observe_modules_do_not_mutate_canonical_state(self):
        machine = BlockMachine()
        bank = machine.address.registers
        watched = (("A", None), ("Y", None), ("K", None), ("H", None),
                   ("RZ", None), ("RP", 0), ("M17", None), ("GRP", None))
        before = [bank.register(name, index).value if index is not None
                  else bank.register(name).value
                  for name, index in watched]
        modules = machine.attach_observe_modules()
        modules["control_store_equivalence"].report()
        modules["protection_equivalence"].run()
        modules["instruction_event_equivalence"].run_scenarios()
        after = [bank.register(name, index).value if index is not None
                 else bank.register(name).value
                 for name, index in watched]
        self.assertEqual(after, before)

    def test_observe_modules_are_rejected_in_legacy_profile(self):
        machine = BlockMachine(hardware_blocks=False)
        with self.assertRaises(RuntimeError):
            machine.attach_observe_modules()

    def test_wave4_profiles_are_explicit_and_not_implicit(self):
        from hardware_io_profile import HardwareIoProfile, HardwareIoProfileError
        from interrupt_delivery import InterruptDelivery

        machine = self.machine
        self.assertIsNone(machine.extracode)
        self.assertFalse(hasattr(machine, "interrupt_delivery"))
        profile = HardwareIoProfile()
        self.assertIsNone(profile.machine)
        self.assertFalse(profile.attached)
        machine.extracode = lambda name, eff, cpu: None
        with self.assertRaises(HardwareIoProfileError):
            HardwareIoProfile(machine)
        delivery = InterruptDelivery(supervisor=machine.supervisor_block)
        self.assertIs(delivery.supervisor, machine.supervisor_block)
        self.assertIs(delivery.controller.registers, machine.address.registers)
        report = delivery.report()
        self.assertEqual(0, report["delivered"])
        self.assertEqual(0, report["unsupported_total"])
        self.assertEqual("unknown", report["timing_status"])
        self.assertNotIn("interrupt_delivery", machine.__dict__)

    def test_legacy_mode_without_blocks_still_publishes_immediately(self):
        machine = BlockMachine(hardware_blocks=False)
        machine.write(0o100, 0o321)
        self.assertEqual(machine.memory.read_math(0o100), 0o321)
        machine.mode = 0o12
        self.assertEqual(machine.mode, 0o12)
        self.assertFalse(hasattr(machine, "decode_block"))
        self.assertFalse(hasattr(machine, "microcode_block"))
        self.assertFalse(hasattr(machine, "uvu_block"))


if __name__ == "__main__":
    unittest.main()
