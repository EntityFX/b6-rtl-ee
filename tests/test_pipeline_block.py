import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from pipeline_block import (  # noqa: E402
    BAK_CAPACITY, BRZ_CAPACITY, BUFFER_KINDS, OPCODE_TO_AU,
    BakBrzBlock, PipelineError, StoreAcceptance, build_pipeline_circuit,
    decode_command, encode_command,
)


class FakeMemory:
    def __init__(self):
        self.writes = []

    def write_raw(self, address, raw):
        self.writes.append((address, raw))


class PipelineBlockTests(unittest.TestCase):
    def setUp(self):
        self.block = BakBrzBlock()

    def test_command_word_decodes_all_sources(self):
        cases = [
            (0x0000, "buffer_read", 0),
            (0x0083, "buffer_write", 3),
            (0x0102, "immediate", 2),
            (0x8004, "index_register", 4),
            (0x10805, "external_device", 5),
        ]
        for raw, source, number in cases:
            word = decode_command(raw)
            self.assertEqual(word.source, source, hex(raw))
            self.assertEqual(word.raw, raw)
            self.assertEqual(word.buffer_number, number)
            self.assertEqual(word.operation_code, (raw >> 9) & 0x3F)
            self.assertEqual(word.index_operand, raw & 0x7FFF)
        external = decode_command(0x1FFFF)
        self.assertTrue(external.external_read)
        self.assertTrue(external.suppresses_external_control)
        self.assertEqual(external.external_address, 0x7FF)
        self.assertEqual(external.buffer_class_flags, 7)
        self.assertFalse(external.writes_control_registers)
        write = decode_command(0x08C3)
        self.assertTrue(write.writes_control_registers)
        self.assertEqual(write.control_flags, 3)
        self.assertEqual(write.buffer_class_flags, 0)
        self.assertFalse(decode_command(0x0083).writes_control_registers)

    def test_all_staged_encodings_round_trip(self):
        for name, code in OPCODE_TO_AU.items():
            if name in ("e+n", "e-n"):
                raw = encode_command(name, immediate=0o17)
                self.assertEqual(decode_command(raw).operation_code, code)
                self.assertEqual(decode_command(raw).immediate_operand, 0o17)
                self.assertEqual(decode_command(raw).source, "immediate")
            else:
                for kind in BUFFER_KINDS:
                    raw = encode_command(name, buffer_kind=kind, number=7)
                    word = decode_command(raw)
                    self.assertEqual(word.operation_code, code, name)
                    self.assertEqual(word.buffer_number, 7)
                    self.assertEqual(word.index_operand & 7, 7)
                    # Buffer-kind flags (bits 3/4/5) are independent of the
                    # source bits: C# Encode never raises bit 7 by itself.
                    self.assertEqual(word.source, "buffer_read")
        with self.assertRaises(ValueError):
            encode_command("uza", buffer_kind=0)
        with self.assertRaises(ValueError):
            encode_command("e+n", immediate=128)
        with self.assertRaises(ValueError):
            encode_command("a+x", buffer_kind=4)
        with self.assertRaises(IndexError):
            encode_command("a+x", buffer_kind=0, number=8)
        with self.assertRaises(ValueError):
            decode_command(1 << 17)
        with self.assertRaises(ValueError):
            decode_command(-1)

    def test_bak_four_slots_and_peek_does_not_free(self):
        block = self.block
        commands = [encode_command("a+x", buffer_kind=0, number=i) for i in range(5)]
        for command in commands[:4]:
            self.assertTrue(block.try_receive(command))
        self.assertFalse(block.try_receive(commands[4]))
        self.assertEqual(block.count, 4)
        self.assertEqual(block.receive, 0)
        self.assertEqual(block.snapshot(), commands[:4])
        self.assertEqual(block.peek(), commands[0])
        self.assertEqual(block.peek(), commands[0])
        self.assertEqual(block.snapshot(), commands[:4])
        with self.assertRaises(ValueError):
            block.try_receive(1 << 17)

    def test_pvr_requires_rpk_and_ready_operand(self):
        block = self.block
        command = encode_command("a+x", buffer_kind=0)
        block.try_receive(command)
        self.assertFalse(block.try_accept_operand(False))
        self.assertFalse(block.try_accept_operand(True))
        block.grant_permission()
        self.assertFalse(block.try_accept_operand(False))
        self.assertTrue(block.try_accept_operand(True))
        self.assertEqual(block.prepared, command)
        self.assertIsNone(block.peek())
        self.assertEqual(block.count, 0)
        self.assertFalse(block.permission)
        self.assertFalse(block.try_accept_operand(True))
        with self.assertRaises(TypeError):
            block.try_accept_operand(1)

    def test_spop_and_izop_are_independent_of_successor(self):
        block = self.block
        first = encode_command("a+x", buffer_kind=0)
        second = encode_command("a-x", buffer_kind=8)
        for command in (first, second):
            block.try_receive(command)
        block.grant_permission()
        self.assertTrue(block.try_accept_operand(True))
        self.assertTrue(block.try_start())
        self.assertEqual(block.active, first)
        self.assertFalse(block.try_start())
        # A prepared successor may exist before IZOP of the active command.
        block.grant_permission()
        self.assertTrue(block.try_accept_operand(True))
        self.assertEqual(block.prepared, second)
        self.assertEqual(block.complete(), first)
        self.assertIsNone(block.active)
        self.assertTrue(block.try_start())
        self.assertEqual(block.complete(), second)
        with self.assertRaises(PipelineError):
            block.complete()

    def test_reject_discard_and_general_clear(self):
        block = self.block
        commands = [encode_command("a+x", buffer_kind=0, number=i) for i in range(3)]
        for command in commands:
            block.try_receive(command)
        self.assertFalse(block.try_reject_operand())
        block.grant_permission()
        self.assertTrue(block.try_reject_operand())
        self.assertEqual(block.snapshot(), commands[1:])
        # Reject drops the command without preparing it (ArithmeticPipelineControl).
        self.assertIsNone(block.prepared)
        block.grant_permission()
        self.assertTrue(block.try_reject_operand())
        block.discard_logical_request()
        self.assertEqual(block.count, 0)
        self.assertIsNone(block.prepared)
        self.assertIsNone(block.active)
        self.assertFalse(block.permission)

        for command in commands:
            block.try_receive(command)
        block.grant_permission()
        block.try_accept_operand(True)
        block.try_start()
        block.general_clear()
        self.assertEqual(block.receive, 0)
        self.assertEqual(block.issue, 0)
        self.assertEqual(block.count, 0)
        self.assertIsNone(block.active)
        self.assertIsNone(block.prepared)
        self.assertFalse(block.permission)
        self.assertEqual(block.brz_has_space(), True)

    def test_brz_capacity_wait_and_zero_bypass(self):
        block = self.block
        for request in range(1, BRZ_CAPACITY + 1):
            self.assertEqual(block.enqueue_store(request, request * 0x100),
                             StoreAcceptance.ACCEPTED)
        self.assertFalse(block.brz_has_space())
        before = [block.brz_register(i) for i in range(BRZ_CAPACITY)]
        self.assertEqual(block.enqueue_store(9, 0x123),
                         StoreAcceptance.WAITING_FOR_SLOT)
        self.assertEqual([block.brz_register(i) for i in range(BRZ_CAPACITY)], before)
        # An existing tag may be overwritten even when all slots are occupied.
        self.assertEqual(block.enqueue_store(1, 0x456), StoreAcceptance.ACCEPTED)
        self.assertEqual(block.brz_read(1), 0x456)
        for request in (0, 0x8000):
            self.assertEqual(block.enqueue_store(request, 0x777),
                             StoreAcceptance.ACCEPTED_ZERO)
        self.assertEqual(len(block._recency), BRZ_CAPACITY)
        with self.assertRaises(ValueError):
            block.enqueue_store(1 << 16, 0)
        with self.assertRaises(ValueError):
            block.enqueue_store(1, 1 << 50)
        with self.assertRaises(ValueError):
            block.brz_find(-1)
        with self.assertRaises(IndexError):
            block.brz_register(8)

    def test_brz_read_touch_changes_recency_not_data(self):
        block = self.block
        for request in (1, 2, 3):
            block.enqueue_store(request, 0x10 + request)
        self.assertEqual(block.brz_read(9), None)
        self.assertEqual(block.brz_read(1), 0x11)
        lease = block.capture_oldest_write()
        self.assertEqual(lease.request, 2)
        self.assertEqual(block.brz_read(1), 0x11)
        self.assertEqual(block.brz_register(0), 0x11)

    def test_physical_target_frozen_at_admission(self):
        page = {"target": 0x111}
        block = BakBrzBlock(translate=lambda request: page["target"])
        self.assertEqual(block.enqueue_store(1, 0x12345), StoreAcceptance.ACCEPTED)
        page["target"] = 0x222
        memory = FakeMemory()
        lease = block.flush_oldest(memory)
        self.assertEqual(lease.physical, 0x111)
        self.assertEqual(memory.writes, [(0x111, 0x12345)])
        self.assertIsNone(block.flush_oldest(memory))
        self.assertEqual(block.brz_has_space(), True)

    def test_publication_lease_invalidated_by_newer_value(self):
        block = self.block
        block.enqueue_store(1, 0x111)
        lease = block.capture_oldest_write()
        block.enqueue_store(1, 0x222)
        self.assertFalse(block.complete_write(lease))
        memory = FakeMemory()
        block.flush_oldest(memory)
        self.assertEqual(memory.writes, [(1, 0x222)])
        with self.assertRaises(TypeError):
            block.complete_write("lease")
        with self.assertRaises(IndexError):
            block.complete_write(type(lease)(8, 1, 1, 1, 1))

    def test_supervisor_publication_reserves_a_slot(self):
        published = []
        block = BakBrzBlock(publication=lambda physical, raw: published.append((physical, raw)))
        for request in range(1, 8):
            block.enqueue_store(request, request)
        block.enable_supervisor_write_publication()
        self.assertEqual(block.enqueue_store(8, 8),
                         StoreAcceptance.ACCEPTED_WITH_PUBLICATION)
        self.assertEqual(published, [(1, 1)])
        self.assertEqual(len(block._recency), BRZ_CAPACITY - 1)
        self.assertEqual(block.capture_oldest_write().request, 2)

        full = BakBrzBlock()
        for request in range(1, 9):
            full.enqueue_store(request, request)
        with self.assertRaises(PipelineError):
            full.enable_supervisor_write_publication()
        no_sink = BakBrzBlock()
        no_sink.reserve_slot = True
        for request in range(1, 8):
            no_sink.enqueue_store(request, request)
        with self.assertRaises(PipelineError):
            no_sink.enqueue_store(8, 8)

    def test_clear_stores_and_reset(self):
        block = self.block
        block.try_receive(0x1234)
        block.enqueue_store(1, 0x55)
        block.enable_supervisor_write_publication()
        block.clear_stores()
        self.assertEqual(block.brz_register(0), 0)
        self.assertEqual(block.brz_read(1), None)
        self.assertEqual(block.count, 1)
        block.reset()
        self.assertEqual(block.count, 0)
        self.assertFalse(block.reserve_slot)
        self.assertEqual(block.snapshot(), [])

    def test_resources_and_netlist_export(self):
        block = self.block
        report = block.resources()
        self.assertEqual(report["nand_gates"], len(block.circuit.gates))
        self.assertEqual(report["packages"], (len(block.circuit.gates) + 3) // 4)
        self.assertEqual(report["part"], "K155LA3")
        self.assertNotIn("delay_ns", report)
        self.assertEqual(report["owners"]["au.queue"], ["BAK"])
        self.assertEqual(report["owners"]["memory.store"], ["BAZ", "BRZ"])
        with tempfile.TemporaryDirectory() as directory:
            path = block.export_netlist(Path(directory) / "pipeline.json")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "besm6-nand-netlist-v1")
            self.assertFalse(data["physical_pinout_verified"])
            with self.assertRaises(FileExistsError):
                block.export_netlist(path)

    def test_cross_check_and_shared_registry(self):
        report = self.block.verify()
        self.assertEqual(report["checked"], 338)
        self.assertEqual(report["gates"], len(build_pipeline_circuit().gates))
        self.assertEqual(self.block.registers.register("BAK", 3).bits, 17)
        self.assertEqual(self.block.registers.register("BRZ", 7).bits, 50)
        self.assertEqual(self.block.registers.register("BAZ", 7).bits, 15)
        self.assertEqual(BAK_CAPACITY, 4)
        self.assertEqual(BRZ_CAPACITY, 8)


if __name__ == "__main__":
    unittest.main()
