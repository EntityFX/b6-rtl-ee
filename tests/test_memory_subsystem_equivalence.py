import json
import random
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from memory_block import PAGE_WORDS, PAGES, MappingError  # noqa: E402
from memory_refresh import READ, REFRESH, WRITE, MemoryArbiterConfig, WORDS  # noqa: E402
from memory_subsystem import (  # noqa: E402
    CPU, DMA, PROTECTED, QUEUE_FULL, STATUS_OK, STATUS_PROTECTED,
)
from memory_subsystem_equivalence import MemorySubsystemEquivalence  # noqa: E402
from register_map import RegisterBank  # noqa: E402


def quiet_config(queue_capacity=16, refresh_interval_ticks=1_000_000):
    """Logical ticks with refresh far away unless explicitly requested."""
    return MemoryArbiterConfig(
        refresh_interval_ticks=refresh_interval_ticks,
        refresh_duration_ticks=1,
        cpu_duration_ticks=1,
        queue_capacity=queue_capacity,
    )


def new_equivalence(queue_capacity=16, refresh_interval_ticks=1_000_000,
                    store_capacity=8, bank=None):
    return MemorySubsystemEquivalence(
        bank=bank,
        config=quiet_config(queue_capacity=queue_capacity,
                            refresh_interval_ticks=refresh_interval_ticks),
        store_capacity=store_capacity,
    )


class SingleOwnerTests(unittest.TestCase):
    def test_one_memory_one_bank_and_one_page_map(self):
        bank = RegisterBank(IntCell)
        eq = new_equivalence(bank=bank)
        self.assertIs(eq.registers, bank)
        self.assertIs(eq.subsystem.registers, bank)
        self.assertIs(eq.memory, eq.subsystem.memory)
        self.assertIs(eq.mapping, eq.subsystem.mapping)
        self.assertIs(eq.memory.mapping, eq.mapping)
        self.assertIs(eq.mapping.registers, bank)
        self.assertFalse(hasattr(eq, "shadow_memory"))
        self.assertFalse(hasattr(eq, "shadow_mapping"))
        report = eq.report()
        self.assertTrue(report["single_memory_instance"])
        self.assertTrue(report["single_register_bank"])
        self.assertTrue(report["page_map_shared"])

    def test_report_has_required_keys_and_unknown_timing(self):
        eq = new_equivalence()
        report = eq.report()
        for key in ("operations", "compared", "grants", "stalls",
                    "mismatches", "assumptions", "unmodelled",
                    "timing_status"):
            self.assertIn(key, report)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report, eq.report())
        json.dumps(report)


class ReadWriteTests(unittest.TestCase):
    def test_direct_read_write_matches_fast_block(self):
        eq = new_equivalence()
        for bit in (0, 23, 24, 47, 48, 49):
            raw = 1 << bit
            eq.write(17, raw)
            self.assertEqual(eq.read(17), raw)
            self.assertEqual(eq.memory.read_raw(17), raw)
        report = eq.report()
        self.assertGreater(report["operations"], 0)
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])

    def test_raw_access_is_compared_without_substituting_the_result(self):
        eq = new_equivalence()
        eq.write_raw(31, 0x2A)
        self.assertEqual(eq.read_raw(31), 0x2A)
        self.assertEqual(eq.subsystem.read(31), 0x2A)
        self.assertEqual(eq.report()["mismatches"], [])


class RemapTests(unittest.TestCase):
    def test_remap_changes_later_access_and_matches_translation(self):
        eq = new_equivalence()
        eq.set_page(1, 7)
        eq.write(PAGE_WORDS + 5, 0x123)
        self.assertEqual(eq.memory.read_raw(7 * PAGE_WORDS + 5), 0x123)
        self.assertEqual(eq.read(PAGE_WORDS + 5), 0x123)

        eq.set_page(1, 8)
        self.assertEqual(eq.read(PAGE_WORDS + 5), 0)
        self.assertEqual(eq.memory.read_raw(7 * PAGE_WORDS + 5), 0x123)
        self.assertEqual(eq.registers.register("RP", 1).value, 8)
        self.assertEqual(eq.report()["mismatches"], [])


class ProtectionTests(unittest.TestCase):
    def test_protected_access_is_refused_without_queueing(self):
        eq = new_equivalence()
        eq.set_protected(2)
        with self.assertRaises(MappingError):
            eq.read(2 * PAGE_WORDS)
        with self.assertRaises(MappingError):
            eq.write(2 * PAGE_WORDS, 1)
        self.assertIsNone(eq.enqueue_read(2 * PAGE_WORDS))
        self.assertIsNone(eq.enqueue_write(2 * PAGE_WORDS, 1))
        self.assertEqual(eq.subsystem.pending_requests, 0)
        self.assertEqual(eq.subsystem.pending_stores, 0)
        self.assertEqual(eq.subsystem.refused[PROTECTED], 2)
        self.assertEqual(eq.report()["mismatches"], [])

        eq.subsystem.write_raw(2 * PAGE_WORDS, 9)
        request_id = eq.enqueue_read(2 * PAGE_WORDS, operand=False)
        completion = eq.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual((completion.status, completion.raw), (STATUS_OK, 9))
        self.assertEqual(eq.report()["mismatches"], [])

    def test_late_protection_is_compared_at_grant(self):
        eq = new_equivalence()
        eq.subsystem.write_raw(0, 0x33)
        request_id = eq.enqueue_read(0)
        eq.set_protected(0)
        completion = eq.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual((completion.status, completion.raw),
                         (STATUS_PROTECTED, None))
        self.assertEqual(eq.report()["mismatches"], [])


class RefreshTests(unittest.TestCase):
    def test_refresh_priority_and_stalls_are_compared(self):
        eq = MemorySubsystemEquivalence(config=MemoryArbiterConfig(
            refresh_interval_ticks=1000, refresh_duration_ticks=3,
            cpu_duration_ticks=1, queue_capacity=8))
        request_id = eq.enqueue_read(9)
        self.assertTrue(eq.request_refresh())
        self.assertIsNone(eq.tick())
        self.assertEqual(eq.subsystem.arbiter.last_grant.kind, REFRESH)
        self.assertEqual(eq.subsystem.pending_requests, 1)
        self.assertEqual(eq.subsystem.arbiter.cpu_stalls, 1)

        self.assertIsNone(eq.tick())
        self.assertIsNone(eq.tick())
        self.assertEqual(eq.subsystem.arbiter.cpu_stalls, 3)
        self.assertEqual(eq.subsystem.pending_requests, 1)

        completion = eq.tick()
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual((completion.start_tick, completion.done_tick), (3, 4))
        report = eq.report()
        self.assertEqual(report["refresh_grants"], 1)
        self.assertEqual(report["grants"], 2)
        self.assertGreaterEqual(report["stalls"], 3)
        self.assertEqual(report["mismatches"], [])

    def test_periodic_refresh_wins_and_keeps_the_request(self):
        eq = new_equivalence(refresh_interval_ticks=2)
        first_id = eq.enqueue_read(1)
        first = eq.tick()
        self.assertEqual((first.request_id, first.kind), (first_id, READ))

        second_id = eq.enqueue_read(2)
        self.assertIsNone(eq.tick())
        self.assertEqual(eq.subsystem.arbiter.last_grant.kind, REFRESH)
        self.assertEqual(eq.subsystem.pending_requests, 1)
        second = eq.tick()
        self.assertEqual((second.request_id, second.address),
                         (second_id, 2))
        self.assertEqual(eq.report()["mismatches"], [])


class DmaTests(unittest.TestCase):
    def test_dma_requests_share_one_fifo_and_match_the_fast_path(self):
        eq = new_equivalence()
        eq.set_page(5, 9)
        write_id = eq.dma_write(5 * PAGE_WORDS + 3, 0x44)
        read_id = eq.dma_read(5 * PAGE_WORDS + 3)
        completions = eq.drain()
        self.assertEqual([item.request_id for item in completions],
                         [write_id, read_id])
        self.assertEqual([item.source for item in completions], [DMA, DMA])
        self.assertEqual(completions[0].raw, 0x44)
        self.assertEqual(completions[1].raw, 0x44)
        self.assertEqual(eq.memory.read_raw(9 * PAGE_WORDS + 3), 0x44)
        report = eq.report()
        self.assertEqual(report["published_writes"], 1)
        self.assertEqual(report["mismatches"], [])

    def test_dma_protected_request_is_refused(self):
        eq = new_equivalence()
        eq.set_protected(5)
        self.assertIsNone(eq.dma_read(5 * PAGE_WORDS))
        self.assertEqual(eq.subsystem.last_refusal["reason"], PROTECTED)
        self.assertEqual(eq.subsystem.pending_requests, 0)
        self.assertEqual(eq.report()["mismatches"], [])


class StoreBufferTests(unittest.TestCase):
    def test_write_target_is_frozen_and_published_once(self):
        eq = new_equivalence()
        eq.set_page(3, 9)
        physical = 9 * PAGE_WORDS + 4
        self.assertEqual(eq.memory.read_raw(physical), 0)
        request_id = eq.enqueue_write(3 * PAGE_WORDS + 4, 0x55)
        self.assertEqual(eq.subsystem.pending_stores, 1)
        self.assertEqual(eq.memory.read_raw(physical), 0)

        eq.set_page(3, 10)
        completion = eq.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual(completion.physical, physical)
        self.assertEqual(eq.memory.read_raw(physical), 0x55)
        self.assertEqual(eq.memory.read_raw(10 * PAGE_WORDS + 4), 0)

        self.assertIsNone(eq.tick())
        self.assertEqual(eq.memory.read_raw(physical), 0x55)
        self.assertEqual(eq.report()["published_writes"], 1)
        self.assertEqual(eq.report()["mismatches"], [])

    def test_two_deferred_writes_same_physical_are_published_in_fifo(self):
        eq = new_equivalence()
        first = eq.enqueue_write(12, 0x111)
        second = eq.enqueue_write(12, 0x222)
        self.assertEqual((first, second), (1, 2))
        self.assertEqual(eq.subsystem.pending_stores, 2)
        # Deferred writes are not published before their grant.
        self.assertEqual(eq.memory.read_raw(12), 0)

        c1 = eq.tick()
        self.assertEqual((c1.request_id, c1.kind), (first, WRITE))
        self.assertEqual((c1.physical, c1.raw, c1.status),
                         (12, 0x111, STATUS_OK))
        self.assertEqual(eq.memory.read_raw(12), 0x111)
        self.assertEqual(eq.subsystem.pending_stores, 1)

        c2 = eq.tick()
        self.assertEqual((c2.request_id, c2.kind), (second, WRITE))
        self.assertEqual((c2.physical, c2.raw, c2.status),
                         (12, 0x222, STATUS_OK))
        self.assertEqual(eq.memory.read_raw(12), 0x222)
        self.assertEqual(eq.subsystem.pending_requests, 0)
        self.assertEqual(eq.subsystem.pending_stores, 0)

        report = eq.report()
        self.assertEqual(report["published_writes"], 2)
        self.assertEqual(report["completions"], 2)
        self.assertEqual(report["mismatches"], [])

    def test_store_overflow_refuses_only_the_new_write(self):
        eq = new_equivalence(store_capacity=1)
        self.assertEqual(eq.enqueue_write(0, 1), 1)
        self.assertIsNone(eq.enqueue_write(1, 2))
        self.assertEqual(eq.subsystem.last_refusal["reason"], "store_full")
        self.assertEqual(eq.subsystem.pending_stores, 1)
        self.assertEqual(eq.subsystem.arbiter.pending_cpu, 1)
        self.assertEqual(eq.report()["mismatches"], [])

        self.assertEqual([item.request_id for item in eq.drain()], [1])
        self.assertEqual(eq.memory.read_raw(0), 1)
        second = eq.enqueue_write(1, 2)
        self.assertEqual(second, 2)
        self.assertEqual(eq.drain()[0].raw, 2)
        self.assertEqual(eq.memory.read_raw(1), 2)
        self.assertEqual(eq.report()["published_writes"], 2)
        self.assertEqual(eq.report()["mismatches"], [])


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

        eq = new_equivalence(
            queue_capacity=len(requests), refresh_interval_ticks=5,
            store_capacity=writes)
        expected_ids = []
        expected_reads = {}
        for index, (kind, address, source, raw) in enumerate(requests, 1):
            if kind == WRITE:
                request_id = eq.enqueue_write(address, raw, source=source)
            else:
                request_id = eq.enqueue_read(address, source=source)
                expected_reads[index] = eq.memory.read_math(address)
            self.assertEqual(request_id, index)
            expected_ids.append(request_id)

        completions = eq.drain()
        self.assertEqual([item.request_id for item in completions],
                         expected_ids)
        self.assertEqual(len({item.request_id for item in completions}),
                         len(requests))
        for completion in completions:
            self.assertEqual(completion.status, STATUS_OK)
            if completion.kind == READ:
                self.assertEqual(completion.raw,
                                 expected_reads[completion.request_id])
        self.assertEqual(eq.subsystem.pending_requests, 0)
        self.assertEqual(eq.subsystem.pending_stores, 0)
        self.assertGreaterEqual(eq.subsystem.arbiter.refresh_grants, 1)
        report = eq.report()
        self.assertEqual(report["completions"], len(requests))
        self.assertEqual(report["published_writes"], writes)
        self.assertEqual(report["mismatches"], [])

    def test_full_queue_refuses_only_the_new_request(self):
        eq = new_equivalence(queue_capacity=2)
        self.assertEqual(eq.enqueue_read(0), 1)
        self.assertEqual(eq.enqueue_write(1, 7), 2)
        self.assertIsNone(eq.enqueue_read(2))
        self.assertEqual(eq.subsystem.last_refusal["reason"], QUEUE_FULL)
        self.assertEqual(eq.subsystem.pending_requests, 2)
        self.assertEqual(eq.subsystem.pending_stores, 1)
        self.assertEqual(eq.report()["mismatches"], [])

        completions = eq.drain()
        self.assertEqual([item.request_id for item in completions], [1, 2])
        self.assertEqual(completions[0].raw, 0)
        self.assertEqual(completions[1].raw, 7)
        self.assertEqual(eq.memory.read_raw(1), 7)
        self.assertEqual(eq.report()["mismatches"], [])


class ResetTests(unittest.TestCase):
    def test_reset_clears_controller_state_and_keeps_storage_mapping(self):
        eq = new_equivalence()
        eq.set_page(2, 5)
        eq.subsystem.write_raw(5 * PAGE_WORDS, 0x123)
        eq.set_protected(3)
        write_id = eq.enqueue_write(2 * PAGE_WORDS + 1, 0x77)
        eq.enqueue_read(5 * PAGE_WORDS)
        self.assertTrue(eq.request_refresh())
        self.assertIsNone(eq.tick())
        self.assertEqual(eq.subsystem.pending_requests, 2)
        self.assertEqual(eq.subsystem.pending_stores, 1)
        self.assertGreater(eq.subsystem.arbiter.refresh_grants, 0)

        eq.reset()
        report = eq.report()
        self.assertEqual(report["grants"], 0)
        self.assertEqual(report["stalls"], 0)
        self.assertEqual(report["completions"], 0)
        self.assertEqual(report["published_writes"], 0)
        self.assertEqual(report["pending_requests"], 0)
        self.assertEqual(report["pending_stores"], 0)
        self.assertEqual(eq.subsystem.completions, ())
        self.assertIsNone(eq.subsystem.completion(write_id))
        self.assertEqual(eq.memory.read_raw(5 * PAGE_WORDS + 1), 0)
        self.assertEqual(eq.memory.read_raw(5 * PAGE_WORDS), 0x123)
        self.assertEqual(eq.mapping.pages[2], 5)
        self.assertTrue(eq.mapping.is_protected(3))
        self.assertEqual(report["mismatches"], [])

        self.assertEqual(eq.enqueue_read(5 * PAGE_WORDS), 1)
        self.assertEqual(eq.drain()[0].raw, 0x123)
        self.assertEqual(eq.report()["mismatches"], [])


class WrongFastRead(MemorySubsystemEquivalence):
    """Inject a wrong observation without touching the subsystem result."""

    def _observe_read_math(self, address, operand=True):
        value = super()._observe_read_math(address, operand)
        if address == 42 and operand:
            return value ^ 1
        return value


class MismatchRecordTests(unittest.TestCase):
    def test_forced_observation_mismatch_is_recorded_not_substituted(self):
        eq = WrongFastRead(config=quiet_config())
        eq.subsystem.write_raw(42, 0x55)
        self.assertEqual(eq.read(42), 0x55)

        report = eq.report()
        self.assertEqual(report["mismatch_count"], 1)
        record = report["mismatches"][0]
        self.assertEqual(record["operation"], "read")
        self.assertEqual(record["address"], 42)
        self.assertEqual(record["actual"], ["ok", 0x55])
        self.assertEqual(record["expected"], ["ok", 0x54])
        self.assertEqual(eq.memory.read_raw(42), 0x55)
        json.dumps(report)


if __name__ == "__main__":
    unittest.main()
