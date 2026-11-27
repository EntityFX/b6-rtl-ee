import json
import random
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from memory_block import (  # noqa: E402
    PAGE_WORDS, PAGES, MappingError, MemoryBlock,
)
from memory_refresh import (  # noqa: E402
    READ, REFRESH, WRITE, MemoryArbiterConfig, WORDS,
)
from memory_subsystem import (  # noqa: E402
    CPU, DMA, PROTECTED, QUEUE_FULL, STATUS_OK, STATUS_PROTECTED, STORE_FULL,
    Completion, MemorySubsystem, MemorySubsystemError,
)
from register_map import RegisterBank  # noqa: E402


def quiet_config(queue_capacity=16, refresh_interval_ticks=1_000_000):
    """Deterministic logical ticks with refresh far away unless requested."""
    return MemoryArbiterConfig(
        refresh_interval_ticks=refresh_interval_ticks,
        refresh_duration_ticks=1,
        cpu_duration_ticks=1,
        queue_capacity=queue_capacity,
    )


class ConstructionTests(unittest.TestCase):
    def test_one_memory_and_one_register_bank_for_rz_rp(self):
        bank = RegisterBank(IntCell)
        subsystem = MemorySubsystem(bank=bank, config=quiet_config())
        self.assertIsInstance(subsystem.memory, MemoryBlock)
        self.assertIs(subsystem.registers, bank)
        self.assertIs(subsystem.mapping.registers, bank)
        self.assertIs(subsystem.mapping._rz, bank.register("RZ"))
        self.assertEqual(len(bank.blocks["memory.mapping"]["RP"]), PAGES)
        for page in range(PAGES):
            self.assertIs(subsystem.mapping._rp[page],
                          bank.register("RP", page))
        self.assertTrue(subsystem.registers_shared)

        subsystem.set_page(4, 19)
        self.assertEqual(bank.register("RP", 4).value, 19)
        subsystem.set_protected(4)
        self.assertEqual(bank.register("RZ").value, 1 << 4)

    def test_injected_memory_is_used_without_a_second_instance(self):
        memory = MemoryBlock()
        subsystem = MemorySubsystem(memory=memory, config=quiet_config())
        self.assertIs(subsystem.memory, memory)
        self.assertIs(subsystem.mapping, memory.mapping)
        self.assertIs(subsystem.registers, memory.registers)
        self.assertIs(subsystem.mapping._rz, memory.registers.register("RZ"))

    def test_ambiguous_or_wrong_memory_argument_is_rejected(self):
        bank = RegisterBank(IntCell)
        with self.assertRaises(ValueError):
            MemorySubsystem(memory=MemoryBlock(), bank=bank)
        with self.assertRaises(TypeError):
            MemorySubsystem(memory="memory")
        with self.assertRaises(TypeError):
            MemorySubsystem(store_capacity=1.0)


class ReadWriteTests(unittest.TestCase):
    def setUp(self):
        self.memory = MemorySubsystem(config=quiet_config())

    def test_direct_read_write_preserves_all_50_bits(self):
        for bit in (0, 23, 24, 47, 48, 49):
            raw = 1 << bit
            self.memory.write(17, raw)
            self.assertEqual(self.memory.read(17), raw)
            self.assertEqual(self.memory.read_raw(17), raw)

    def test_remap_changes_translation_for_later_access(self):
        self.memory.set_page(1, 7)
        self.memory.write(PAGE_WORDS + 5, 0x123)
        self.assertEqual(self.memory.read_raw(7 * PAGE_WORDS + 5), 0x123)
        self.assertEqual(self.memory.read(PAGE_WORDS + 5), 0x123)

        self.memory.set_page(1, 8)
        self.assertEqual(self.memory.read(PAGE_WORDS + 5), 0)
        self.assertEqual(self.memory.read_raw(7 * PAGE_WORDS + 5), 0x123)

    def test_queued_cpu_write_then_read_uses_the_fifo(self):
        write_id = self.memory.enqueue_write(10, 0x55)
        read_id = self.memory.enqueue_read(10)
        self.assertEqual((write_id, read_id), (1, 2))
        self.assertEqual(self.memory.pending_requests, 2)
        self.assertEqual(self.memory.pending_stores, 1)

        completions = self.memory.drain()
        self.assertEqual([item.request_id for item in completions], [1, 2])
        self.assertEqual([item.kind for item in completions], [WRITE, READ])
        self.assertTrue(all(item.status == STATUS_OK for item in completions))
        self.assertEqual(completions[1].raw, 0x55)
        self.assertEqual(self.memory.pending_requests, 0)
        self.assertEqual(self.memory.pending_stores, 0)
        self.assertEqual(self.memory.arbiter.cpu_grants, 2)
        self.assertEqual(self.memory.arbiter.read_grants, 1)
        self.assertEqual(self.memory.arbiter.write_grants, 1)

    def test_protected_access_is_refused_without_queueing(self):
        self.memory.set_protected(2)
        with self.assertRaises(MappingError):
            self.memory.read(2 * PAGE_WORDS)
        with self.assertRaises(MappingError):
            self.memory.write(2 * PAGE_WORDS, 1)

        self.assertIsNone(self.memory.enqueue_read(2 * PAGE_WORDS))
        self.assertEqual(self.memory.last_refusal["reason"], PROTECTED)
        self.assertIsNone(self.memory.enqueue_write(2 * PAGE_WORDS, 1))
        self.assertEqual(self.memory.pending_requests, 0)
        self.assertEqual(self.memory.pending_stores, 0)
        self.assertEqual(self.memory.arbiter.pending_cpu, 0)
        self.assertEqual(self.memory.refused_protected_reads, 1)
        self.assertEqual(self.memory.refused_protected_writes, 1)

        # Instruction-fetch profile may bypass RZ, but writes never do.
        self.memory.write_raw(2 * PAGE_WORDS, 9)
        request_id = self.memory.enqueue_read(2 * PAGE_WORDS, operand=False)
        self.assertIsNotNone(request_id)
        completion = self.memory.drain()[0]
        self.assertEqual((completion.status, completion.raw), (STATUS_OK, 9))

    def test_late_protection_refuses_the_read_at_grant(self):
        self.memory.write_raw(0, 0x33)
        request_id = self.memory.enqueue_read(0)
        self.assertIsNotNone(request_id)
        self.memory.set_protected(0)
        completion = self.memory.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual(completion.status, STATUS_PROTECTED)
        self.assertIsNone(completion.raw)
        self.assertEqual(self.memory.late_protected_reads, 1)

    def test_invalid_requests_raise_and_stay_out_of_the_queue(self):
        for address in (-1, WORDS, 1.0, True, "0", None):
            with self.assertRaises((TypeError, ValueError)):
                self.memory.enqueue_read(address)
            with self.assertRaises((TypeError, ValueError)):
                self.memory.enqueue_write(address, 0)
        for raw in (-1, 1 << 50, 1.0, True, None):
            with self.assertRaises((TypeError, ValueError)):
                self.memory.enqueue_write(0, raw)
        with self.assertRaises(ValueError):
            self.memory.enqueue_read(0, source="disk")
        self.assertEqual(self.memory.pending_requests, 0)
        self.assertEqual(self.memory.pending_stores, 0)


class RefreshTests(unittest.TestCase):
    def test_manual_refresh_preempts_and_stalls_cpu(self):
        subsystem = MemorySubsystem(config=MemoryArbiterConfig(
            refresh_interval_ticks=1000, refresh_duration_ticks=3,
            cpu_duration_ticks=1, queue_capacity=8))
        request_id = subsystem.enqueue_read(9)
        self.assertTrue(subsystem.request_refresh())

        self.assertIsNone(subsystem.tick())
        self.assertEqual(subsystem.arbiter.last_grant.kind, REFRESH)
        self.assertEqual(subsystem.pending_requests, 1)
        self.assertEqual(subsystem.arbiter.cpu_stalls, 1)
        self.assertEqual(subsystem.arbiter.stalls, 1)

        self.assertIsNone(subsystem.tick())
        self.assertIsNone(subsystem.tick())
        self.assertEqual(subsystem.arbiter.cpu_stalls, 3)
        self.assertEqual(subsystem.arbiter.stalls, 3)
        self.assertEqual(subsystem.pending_requests, 1)

        completion = subsystem.tick()
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual(completion.start_tick, 3)
        self.assertEqual(completion.done_tick, 4)
        self.assertEqual(subsystem.report()["refresh_grants"], 1)
        self.assertEqual(subsystem.report()["stalls"], 3)

    def test_periodic_refresh_wins_when_due(self):
        subsystem = MemorySubsystem(config=MemoryArbiterConfig(
            refresh_interval_ticks=2, refresh_duration_ticks=1,
            cpu_duration_ticks=1, queue_capacity=8))
        self.assertIsNotNone(subsystem.enqueue_read(1))
        first = subsystem.tick()
        self.assertEqual(first.kind, READ)

        self.assertIsNotNone(subsystem.enqueue_read(2))
        self.assertIsNone(subsystem.tick())
        self.assertEqual(subsystem.arbiter.last_grant.kind, REFRESH)
        self.assertEqual(subsystem.arbiter.cpu_stalls, 1)
        self.assertEqual(subsystem.pending_requests, 1)

        second = subsystem.tick()
        self.assertEqual((second.kind, second.address), (READ, 2))
        self.assertEqual(subsystem.pending_requests, 0)


class DmaTests(unittest.TestCase):
    def setUp(self):
        self.memory = MemorySubsystem(config=quiet_config())

    def test_dma_write_then_cpu_and_dma_reads_share_one_fifo(self):
        dma_write = self.memory.dma_write(20, 0xAA)
        cpu_read = self.memory.enqueue_read(20)
        dma_read = self.memory.dma_read(20)
        self.assertEqual((dma_write, cpu_read, dma_read), (1, 2, 3))

        report = self.memory.report()
        self.assertEqual(report["pending_dma"], 2)
        self.assertEqual(report["pending_cpu"], 1)
        self.assertEqual(report["pending_writes"], 1)
        self.assertEqual(report["pending_reads"], 2)

        completions = self.memory.drain()
        self.assertEqual([item.request_id for item in completions], [1, 2, 3])
        self.assertEqual([item.source for item in completions],
                         [DMA, CPU, DMA])
        self.assertEqual(completions[0].raw, 0xAA)
        self.assertEqual(completions[1].raw, 0xAA)
        self.assertEqual(completions[2].raw, 0xAA)
        self.assertEqual(self.memory.completed_dma, 2)
        self.assertEqual(self.memory.completed_cpu, 1)
        self.assertEqual(self.memory.report()["dma_grants"], 2)

    def test_dma_request_uses_page_map_and_protection(self):
        self.memory.set_page(5, 9)
        request_id = self.memory.dma_write(5 * PAGE_WORDS + 3, 0x44)
        completion = self.memory.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual(completion.physical, 9 * PAGE_WORDS + 3)
        self.assertEqual(self.memory.read_raw(9 * PAGE_WORDS + 3), 0x44)

        self.memory.set_protected(5)
        self.assertIsNone(self.memory.dma_read(5 * PAGE_WORDS))
        self.assertEqual(self.memory.last_refusal["reason"], PROTECTED)


class StoreBufferTests(unittest.TestCase):
    def test_write_target_is_frozen_and_published_only_on_grant(self):
        subsystem = MemorySubsystem(config=quiet_config())
        subsystem.set_page(3, 9)
        request_id = subsystem.enqueue_write(3 * PAGE_WORDS + 4, 0x55)
        self.assertEqual(subsystem.pending_stores, 1)
        self.assertEqual(subsystem.read_raw(9 * PAGE_WORDS + 4), 0)

        subsystem.set_page(3, 10)
        completion = subsystem.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual(completion.physical, 9 * PAGE_WORDS + 4)
        self.assertEqual(subsystem.read_raw(9 * PAGE_WORDS + 4), 0x55)
        self.assertEqual(subsystem.read_raw(10 * PAGE_WORDS + 4), 0)
        self.assertEqual(subsystem.pending_stores, 0)

    def test_accepted_write_survives_later_protection_change(self):
        subsystem = MemorySubsystem(config=quiet_config())
        subsystem.set_page(4, 6)
        subsystem.enqueue_write(4 * PAGE_WORDS + 1, 0x77)
        subsystem.set_protected(4)
        completion = subsystem.drain()[0]
        self.assertEqual(completion.status, STATUS_OK)
        self.assertEqual(subsystem.read_raw(6 * PAGE_WORDS + 1), 0x77)
        self.assertEqual(subsystem.late_protected_reads, 0)

    def test_store_overflow_is_explicit_and_does_not_lose_the_first_write(self):
        subsystem = MemorySubsystem(config=quiet_config(), store_capacity=1)
        first = subsystem.enqueue_write(0, 1)
        self.assertEqual(first, 1)
        self.assertIsNone(subsystem.enqueue_write(1, 2))
        self.assertEqual(subsystem.last_refusal["reason"], STORE_FULL)
        self.assertEqual(subsystem.arbiter.pending_cpu, 1)
        self.assertEqual(subsystem.pending_stores, 1)

        self.assertEqual([item.request_id for item in subsystem.drain()], [1])
        self.assertEqual(subsystem.read_raw(0), 1)
        second = subsystem.enqueue_write(1, 2)
        self.assertEqual(second, 2)
        self.assertEqual(subsystem.drain()[0].raw, 2)
        self.assertEqual(subsystem.read_raw(1), 2)


class NoLossTests(unittest.TestCase):
    def test_random_mixed_requests_complete_once_in_fifo_order(self):
        rng = random.Random(606)
        requests = []
        for _ in range(24):
            kind = READ if rng.randrange(2) else WRITE
            address = rng.randrange(WORDS)
            source = DMA if rng.randrange(3) == 0 else CPU
            raw = rng.randrange(1 << 50) if kind == WRITE else None
            requests.append((kind, address, source, raw))
        writes = sum(1 for kind, *_ in requests if kind == WRITE)

        subsystem = MemorySubsystem(
            config=quiet_config(queue_capacity=len(requests),
                                refresh_interval_ticks=5),
            store_capacity=writes)
        expected_ids = []
        shadow = {}
        expected_reads = {}
        for index, (kind, address, source, raw) in enumerate(requests, 1):
            if kind == WRITE:
                request_id = subsystem.enqueue_write(
                    address, raw, source=source)
                shadow[address] = raw
            else:
                request_id = subsystem.enqueue_read(
                    address, source=source)
                expected_reads[index] = shadow.get(address, 0)
            self.assertEqual(request_id, index)
            expected_ids.append(request_id)

        completions = subsystem.drain()
        self.assertEqual([item.request_id for item in completions],
                         expected_ids)
        self.assertEqual(len({item.request_id for item in completions}),
                         len(requests))
        for completion in completions:
            self.assertEqual(completion.status, STATUS_OK)
            if completion.kind == READ:
                self.assertEqual(completion.raw,
                                 expected_reads[completion.request_id])
        self.assertEqual(subsystem.pending_requests, 0)
        self.assertEqual(subsystem.pending_stores, 0)
        self.assertEqual(subsystem.accepted, len(requests))
        self.assertEqual(subsystem.completed, len(requests))
        self.assertEqual(subsystem.completed_reads + subsystem.completed_writes,
                         len(requests))
        self.assertGreaterEqual(subsystem.arbiter.refresh_grants, 1)

    def test_full_queue_refuses_only_the_new_request(self):
        subsystem = MemorySubsystem(
            config=quiet_config(queue_capacity=2))
        self.assertEqual(subsystem.enqueue_read(0), 1)
        self.assertEqual(subsystem.enqueue_write(1, 7), 2)
        self.assertIsNone(subsystem.enqueue_read(2))
        self.assertEqual(subsystem.last_refusal["reason"], QUEUE_FULL)
        self.assertEqual(subsystem.pending_requests, 2)
        self.assertEqual(subsystem.pending_stores, 1)
        self.assertEqual(subsystem.refused[QUEUE_FULL], 1)

        completions = subsystem.drain()
        self.assertEqual([item.request_id for item in completions], [1, 2])
        self.assertEqual(completions[0].raw, 0)
        self.assertEqual(completions[1].raw, 7)
        self.assertEqual(subsystem.read_raw(1), 7)


class ResetTests(unittest.TestCase):
    def test_reset_clears_controller_state_and_keeps_storage_and_mapping(self):
        subsystem = MemorySubsystem(config=quiet_config())
        subsystem.set_page(2, 5)
        subsystem.write_raw(5 * PAGE_WORDS, 0x123)
        subsystem.set_protected(3)
        write_id = subsystem.enqueue_write(2 * PAGE_WORDS + 1, 0x77)
        subsystem.enqueue_read(5 * PAGE_WORDS)
        self.assertTrue(subsystem.request_refresh())
        self.assertIsNone(subsystem.tick())  # refresh preempts the queue
        self.assertEqual(subsystem.pending_requests, 2)
        self.assertEqual(subsystem.pending_stores, 1)
        self.assertGreater(subsystem.arbiter.refresh_grants, 0)

        subsystem.reset()
        report = subsystem.report()
        self.assertEqual(report["now_tick"], 0)
        self.assertEqual(report["pending"], 0)
        self.assertEqual(report["pending_requests"], 0)
        self.assertEqual(report["pending_stores"], 0)
        self.assertEqual(report["grants"], 0)
        self.assertEqual(report["stalls"], 0)
        self.assertEqual(report["refresh_grants"], 0)
        self.assertEqual(subsystem.completions, ())
        self.assertIsNone(subsystem.completion(write_id))
        self.assertIsNone(subsystem.last_completion)
        self.assertIsNone(subsystem.last_refusal)

        # The accepted-but-unpublished write did not leak into storage.
        self.assertEqual(subsystem.read_raw(5 * PAGE_WORDS + 1), 0)
        self.assertEqual(subsystem.read_raw(5 * PAGE_WORDS), 0x123)
        # Mapping and storage are retained.
        self.assertEqual(subsystem.pages[2], 5)
        self.assertTrue(subsystem.mapping.is_protected(3))

        self.assertEqual(subsystem.enqueue_read(5 * PAGE_WORDS), 1)
        completion = subsystem.drain()[0]
        self.assertEqual(completion.raw, 0x123)


class ReportTests(unittest.TestCase):
    def test_fresh_report_is_json_ready_and_declares_unknown_timing(self):
        subsystem = MemorySubsystem(config=quiet_config())
        report = subsystem.report()
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["memory"]["words"], WORDS)
        self.assertEqual(report["memory"]["word_bits"], 50)
        self.assertTrue(report["memory"]["single_instance"])
        self.assertTrue(report["memory"]["registers_shared_with_page_map"])
        self.assertEqual(report["pending"], 0)
        self.assertEqual(report["pending_cpu"], 0)
        self.assertEqual(report["pending_dma"], 0)
        self.assertEqual(report["grants"], 0)
        self.assertEqual(report["stalls"], 0)
        self.assertEqual(report["refresh_grants"], 0)
        self.assertEqual(report["protection"]["mask"], 0)
        self.assertEqual(report["protection"]["protected_pages"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        json.dumps(report)

    def test_report_tracks_activity_and_does_not_mutate_state(self):
        subsystem = MemorySubsystem(config=quiet_config())
        subsystem.set_protected(0)
        self.assertIsNone(subsystem.enqueue_read(0))  # protected refusal
        self.assertIsNotNone(subsystem.enqueue_write(PAGE_WORDS, 0x11))
        read_id = subsystem.enqueue_read(PAGE_WORDS)
        subsystem.drain()

        report = subsystem.report()
        self.assertEqual(report["grants"], 2)
        self.assertEqual(report["cpu_grants"], 2)
        self.assertEqual(report["dma_grants"], 0)
        self.assertEqual(report["read_grants"], 1)
        self.assertEqual(report["write_grants"], 1)
        self.assertEqual(report["completed"], 2)
        self.assertEqual(report["completed_reads"], 1)
        self.assertEqual(report["completed_writes"], 1)
        self.assertEqual(report["refused"]["protected"], 1)
        self.assertEqual(report["protection"]["protected_pages"], [0])
        self.assertEqual(report["protection"]["refused_reads"], 1)
        self.assertEqual(report["protection"]["refused_writes"], 0)
        self.assertEqual(report["pending"], 0)
        self.assertEqual(report["last_completion"]["request_id"], read_id)
        self.assertEqual(report["last_completion"]["raw"], 0x11)
        self.assertEqual(report, subsystem.report())
        json.dumps(report)

    def test_completion_lookup_and_internal_consistency(self):
        subsystem = MemorySubsystem(config=quiet_config())
        request_id = subsystem.enqueue_read(3)
        self.assertIsNone(subsystem.completion(request_id))
        completion = subsystem.tick()
        self.assertIsInstance(completion, Completion)
        self.assertIs(subsystem.completion(request_id), completion)
        self.assertEqual(subsystem.report()["last_completion"]["request_id"],
                         request_id)
        with self.assertRaises(TypeError):
            subsystem.completion("1")

    def test_metadata_mismatch_is_reported_not_hidden(self):
        subsystem = MemorySubsystem(config=quiet_config())
        # Bypassing the subsystem is not a supported path; the mismatch must
        # be an explicit error rather than a lost or misapplied request.
        subsystem.arbiter.enqueue_read(2)
        subsystem.enqueue_read(1)
        with self.assertRaises(MemorySubsystemError):
            subsystem.tick()


if __name__ == "__main__":
    unittest.main()
