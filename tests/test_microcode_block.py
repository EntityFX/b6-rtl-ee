import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from decode_block import OpcodeTable  # noqa: E402
from microcode_block import (  # noqa: E402
    CONTROL_NAMES, KINDS, OPCODE_COUNT, STAGE_NAMES,
    MicrocodeBlock, MicrocodeRom, build_microcode_circuit,
    decode_control_word, encode_control_word,
)
from pipeline_block import BakBrzBlock, encode_command  # noqa: E402
from register_map import REGISTERS, RegisterBank  # noqa: E402


class MicrocodeBlockTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        self.block = MicrocodeBlock(bank=self.bank)

    def test_owns_only_ucommand_in_the_shared_bank(self):
        self.assertIs(self.block.registers, self.bank)
        self.assertEqual(list(self.bank.blocks["cu.microcode"]), ["UCOMMAND"])
        self.assertIs(self.block._ucommand, self.bank.register("UCOMMAND"))
        spec = next(r for r in REGISTERS if r.id == "UCOMMAND")
        self.assertEqual((spec.bits, spec.count, spec.block), (48, 1, "cu.microcode"))
        self.assertEqual(spec.certainty, "estimate")

    def test_nand_netlist_and_exhaustive_cross_check(self):
        circuit = build_microcode_circuit()
        resources = self.block.resources()
        self.assertEqual(resources["nand_gates"], len(circuit.gates))
        self.assertEqual(resources["nand_gates"], 93)
        self.assertEqual(resources["max_logic_depth"], 18)
        self.assertEqual(resources["packages"], 24)
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(self.block.verify(), {"checked": 2304, "gates": 93})

    def test_rom_covers_every_opcode_kind_without_historical_claim(self):
        table = OpcodeTable()
        self.assertEqual(table.report()["entries"], OPCODE_COUNT)
        self.assertEqual(len(self.block.rom.entries), 4 * len(KINDS))
        self.assertEqual(set(STAGE_NAMES), {"IDLE", "PREPARED", "ACTIVE", "COMPLETE"})
        for kind in KINDS:
            for stage, strobe, next_stage in (
                (0, "rpk", 1), (1, "spop", 2), (2, "izop", 3), (3, "retire", 0)):
                entry = self.block.rom.select(stage, kind)
                self.assertEqual((entry.strobe, entry.next_stage), (strobe, next_stage))
                self.assertEqual(entry.confidence, "assumption")
                self.assertIn("not reconstructed", entry.source.lower())
        report = self.block.rom.report()
        self.assertIsNone(report["packages"])
        self.assertEqual(report["confidence"], "assumption")
        for index in range(OPCODE_COUNT):
            self.assertIn(table.select(index)["kind"], KINDS)

    def test_control_word_round_trip_and_strict_validation(self):
        word = encode_control_word(2, 3, frozenset(("izop",)), 42)
        fields = decode_control_word(word)
        self.assertEqual(fields["stage"], 2)
        self.assertEqual(fields["next_stage"], 3)
        self.assertEqual(fields["strobes"], frozenset(("izop",)))
        self.assertEqual(fields["opcode_index"], 42)
        self.assertEqual(fields["reserved"], 0)
        with self.assertRaises(IndexError):
            encode_control_word(4, 0, frozenset(), 0)
        with self.assertRaises(IndexError):
            encode_control_word(0, 0, frozenset(), 80)
        with self.assertRaises(ValueError):
            encode_control_word(0, 0, frozenset(("magic",)), 0)
        with self.assertRaises(ValueError):
            decode_control_word(1 << 48)

    def test_observe_records_a_word_without_advancing_the_stage(self):
        step = self.block.observe(7, "arithmetic")
        self.assertEqual(step.stage, 0)
        self.assertEqual(step.next_stage, 0)
        self.assertEqual(step.opcode_index, 7)
        self.assertIn("rpk", step.strobes)
        self.assertNotIn("pvr", step.strobes)
        self.assertEqual(self.block.stage, 0)
        self.assertEqual(self.block.read_control_word(), step.control_word)

    def test_four_stage_handshake_sequence(self):
        self.block.issue(4, "memory")
        pvr = self.block.tick(queued=True, operand_ready=True)
        self.assertTrue({"rpk", "pvr"} <= pvr.strobes)
        self.assertEqual((pvr.stage, pvr.next_stage), (0, 1))

        spop = self.block.tick()
        self.assertIn("spop", spop.strobes)
        self.assertEqual((spop.stage, spop.next_stage), (1, 2))

        izop = self.block.tick()
        self.assertIn("izop", izop.strobes)
        self.assertEqual((izop.stage, izop.next_stage), (2, 3))

        retire = self.block.tick()
        self.assertIn("retire", retire.strobes)
        self.assertEqual((retire.stage, retire.next_stage), (3, 0))
        self.assertEqual(self.block.stage, 0)

    def test_fault_holds_issue_but_does_not_cancel_izop(self):
        self.block.issue(9, "arithmetic")
        held = self.block.tick(queued=True, operand_ready=True, fault=True)
        self.assertNotIn("rpk", held.strobes)
        self.assertNotIn("pvr", held.strobes)
        self.assertIn("hold", held.strobes)
        self.assertEqual(held.next_stage, 0)

        self.block.issue(9, "arithmetic")
        self.block.tick(queued=True, operand_ready=True)
        self.block.tick()
        completing = self.block.tick(fault=True)
        self.assertIn("izop", completing.strobes)
        self.assertEqual(completing.next_stage, 3)

    def test_completion_hold_and_general_clear(self):
        self.block.issue(11, "control")
        self.block.tick(queued=True, operand_ready=True)
        self.block.tick()
        blocked = self.block.tick(completion_held=True)
        self.assertNotIn("izop", blocked.strobes)
        self.assertIn("hold", blocked.strobes)
        self.assertEqual(blocked.next_stage, 2)

        cleared = self.block.tick(general_clear=True)
        self.assertIn("clear", cleared.strobes)
        self.assertEqual((cleared.stage, cleared.next_stage), (0, 0))
        self.assertEqual(self.block.stage, 0)

    def test_injected_rom_and_create_only_netlist_export(self):
        class SpyRom(MicrocodeRom):
            def __init__(self):
                super().__init__()
                self.calls = []

            def select(self, stage, kind=None):
                self.calls.append((stage, kind))
                return super().select(stage, kind)

        rom = SpyRom()
        block = MicrocodeBlock(bank=self.bank, rom=rom)
        block.observe(1, "index")
        self.assertIs(block.rom, rom)
        self.assertTrue(rom.calls)
        with self.assertRaises(TypeError):
            MicrocodeBlock(bank=self.bank, rom=object())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "micro.json"
            block.export_netlist(path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["name"], "besm6-cu-microcode")
            with self.assertRaises(FileExistsError):
                block.export_netlist(path)

    def test_signals_are_announcements_not_pipeline_mutations(self):
        pipeline = BakBrzBlock()
        command = encode_command("a+x", buffer_kind=0)
        self.assertTrue(pipeline.try_receive(command))
        self.block.issue(4, "arithmetic")
        step = self.block.tick(queued=True, operand_ready=True)
        self.assertEqual(pipeline.count, 1)
        self.assertFalse(pipeline.permission)
        self.assertIsNone(pipeline.prepared)
        # The caller replays announced strobes through the owning block.
        if "rpk" in step.strobes:
            pipeline.grant_permission()
        if "pvr" in step.strobes:
            self.assertTrue(pipeline.try_accept_operand(True))
        self.assertEqual(pipeline.prepared, command)

    def test_invalid_inputs_are_rejected_not_skipped(self):
        with self.assertRaises(IndexError):
            self.block.issue(OPCODE_COUNT)
        with self.assertRaises(IndexError):
            self.block.rom.select(4)
        with self.assertRaises(ValueError):
            self.block.issue(1, "made_up_kind")
        with self.assertRaises(ValueError):
            self.block.rom.select(0, "made_up_kind")
        with self.assertRaises(TypeError):
            self.block.tick(queued=1)
        with self.assertRaises(TypeError):
            self.block.tick(fault=1)
        step = self.block.tick()
        self.assertIsInstance(step.control_word, int)
        self.assertLessEqual(step.control_word, (1 << 48) - 1)


if __name__ == "__main__":
    unittest.main()
