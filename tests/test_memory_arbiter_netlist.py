"""Targeted tests for the observe-only memory arbiter NAND network."""
import itertools
import json
import random
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from memory_arbiter_netlist import (  # noqa: E402
    BLOCK, CONTROL_BITS, OUTPUT_BITS, SCHEMA, build_circuit,
    control_inputs, evaluate_control, reference_control, resources,
    MemoryArbiterNetlist,
)
from memory_block import PAGE_WORDS, MappingError  # noqa: E402
from memory_refresh import REFRESH, MemoryArbiterConfig  # noqa: E402
from memory_subsystem import (  # noqa: E402
    CPU, DMA, QUEUE_FULL, STORE_FULL, STATUS_OK, STATUS_PROTECTED,
)
from memory_subsystem_equivalence import MemorySubsystemEquivalence  # noqa: E402
from netlist import Logic  # noqa: E402


def quiet_config(queue_capacity=16, refresh_interval_ticks=1_000_000):
    """Logical ticks with periodic refresh far away unless explicitly requested."""
    return MemoryArbiterConfig(
        refresh_interval_ticks=refresh_interval_ticks,
        refresh_duration_ticks=1,
        cpu_duration_ticks=1,
        queue_capacity=queue_capacity,
    )


def new_netlist(queue_capacity=16, refresh_interval_ticks=1_000_000,
                store_capacity=8, bank=None):
    return MemoryArbiterNetlist(
        bank=bank,
        config=quiet_config(queue_capacity=queue_capacity,
                            refresh_interval_ticks=refresh_interval_ticks),
        store_capacity=store_capacity,
    )


class CircuitTests(unittest.TestCase):
    def test_build_circuit_is_fresh_acyclic_and_resources_match(self):
        first = build_circuit()
        second = build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.gates, second.gates)
        self.assertEqual(len(first.gates), len(second.gates))
        self.assertGreater(len(first.gates), 0)
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)

        report = resources()
        self.assertEqual(report["nand_gates"], len(first.gates))
        self.assertEqual(report["packages"], (len(first.gates) + 3) // 4)
        self.assertEqual(report["unused_nand_sections"],
                         report["packages"] * 4 - report["nand_gates"])
        self.assertEqual(report["part"], "K155LA3")
        self.assertEqual(report["sections_per_package"], 4)
        self.assertGreater(report["depth"], 0)
        self.assertEqual(new_netlist().resources(), report)

    def test_exhaustive_control_vectors_match_reference(self):
        circuit = build_circuit()
        checked = 0
        for bits in itertools.product((0, 1), repeat=len(CONTROL_BITS)):
            values = dict(zip(CONTROL_BITS, bits))
            inputs = control_inputs(
                **values, store_physical=0x2A, request_physical=0x2A,
                store_raw=0x55, request_raw=0x55)
            actual = circuit.evaluate(inputs)
            expected = reference_control(
                **values, store_physical=0x2A, request_physical=0x2A,
                store_raw=0x55, request_raw=0x55)
            for name in OUTPUT_BITS:
                self.assertEqual(int(actual[name].value), expected[name],
                                 (values, name, actual[name], expected[name]))
                checked += 1
        self.assertEqual(checked, 64 * len(OUTPUT_BITS))

    def test_store_publication_requires_frozen_match(self):
        good = evaluate_control(
            requests_waiting=1, head_is_write=1, store_pending=1,
            store_physical=31, request_physical=31,
            store_raw=0x123, request_raw=0x123)
        self.assertIs(good["store_match"], Logic.ONE)
        self.assertIs(good["grant_write"], Logic.ONE)
        self.assertIs(good["publish_store"], Logic.ONE)

        bad_address = evaluate_control(
            requests_waiting=1, head_is_write=1, store_pending=1,
            store_physical=31, request_physical=32,
            store_raw=0x123, request_raw=0x123)
        self.assertIs(bad_address["grant_write"], Logic.ONE)
        self.assertIs(bad_address["store_match"], Logic.ZERO)
        self.assertIs(bad_address["publish_store"], Logic.ZERO)

        bad_raw = evaluate_control(
            requests_waiting=1, head_is_write=1, store_pending=1,
            store_physical=31, request_physical=31,
            store_raw=0x123, request_raw=0x124)
        self.assertIs(bad_raw["publish_store"], Logic.ZERO)

        no_store = evaluate_control(
            requests_waiting=1, head_is_write=1, store_pending=0,
            store_physical=31, request_physical=31,
            store_raw=0x123, request_raw=0x123)
        self.assertIs(no_store["grant_write"], Logic.ONE)
        self.assertIs(no_store["publish_store"], Logic.ZERO)

    def test_unknown_levels_are_not_silently_zeroed(self):
        unknown_refresh = evaluate_control(
            requests_waiting=1, head_is_write=1, store_pending=1,
            x_level="refresh_due")
        for name in ("grant_refresh", "grant_request", "grant_cpu",
                     "grant_write", "stall", "idle", "publish_store"):
            self.assertIs(unknown_refresh[name], Logic.X, name)
        self.assertIs(unknown_refresh["grant_dma"], Logic.ZERO)
        self.assertIs(unknown_refresh["grant_read"], Logic.ZERO)
        self.assertIs(unknown_refresh["store_match"], Logic.ONE)

        unknown_busy = evaluate_control(
            requests_waiting=1, head_is_write=1, store_pending=1,
            z_level="busy")
        for name in ("grant_request", "grant_cpu", "grant_write", "stall",
                     "stall_cpu", "idle", "publish_store"):
            self.assertIs(unknown_busy[name], Logic.X, name)
        self.assertIs(unknown_busy["grant_refresh"], Logic.ZERO)
        self.assertIs(unknown_busy["stall_refresh"], Logic.ZERO)
        self.assertNotIn(Logic.Z, unknown_busy.values())


class SingleMemoryTests(unittest.TestCase):
    def test_injected_equivalence_is_the_only_memory_owner(self):
        eq = MemorySubsystemEquivalence(config=quiet_config())
        net = MemoryArbiterNetlist(equivalence=eq)
        self.assertIs(net.eq, eq)
        self.assertIs(net.subsystem, eq.subsystem)
        self.assertIs(net.memory, eq.memory)
        self.assertIs(net.mapping, eq.memory.mapping)
        self.assertIs(net.registers, eq.registers)
        self.assertIs(net.registers, eq.subsystem.registers)
        self.assertFalse(hasattr(net, "shadow_memory"))
        self.assertFalse(hasattr(net, "shadow_store"))
        self.assertFalse(hasattr(net, "shadow_mapping"))
        report = net.report()
        self.assertTrue(report["single_memory_instance"])
        self.assertTrue(report["single_register_bank"])
        self.assertTrue(report["page_map_shared"])

    def test_construction_rejects_ambiguous_ownership(self):
        eq = MemorySubsystemEquivalence(config=quiet_config())
        with self.assertRaises(TypeError):
            MemoryArbiterNetlist(equivalence=object())
        with self.assertRaises(ValueError):
            MemoryArbiterNetlist(equivalence=eq, store_capacity=4)

    def test_report_schema_flags_and_determinism(self):
        net = new_netlist()
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified",
                    "nand_compared", "equivalence_compared"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["block"], BLOCK)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("nand_gates", "packages", "depth", "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        self.assertEqual(report, net.report())
        json.dumps(report)


class CrossCheckTests(unittest.TestCase):
    def test_read_write_remap_and_protected_access(self):
        net = new_netlist()
        net.write(17, 0x2A)
        self.assertEqual(net.read(17), 0x2A)

        net.set_page(1, 7)
        net.write(PAGE_WORDS + 5, 0x123)
        self.assertEqual(net.memory.read_raw(7 * PAGE_WORDS + 5), 0x123)
        self.assertEqual(net.read(PAGE_WORDS + 5), 0x123)
        net.set_page(1, 8)
        self.assertEqual(net.read(PAGE_WORDS + 5), 0)

        net.set_protected(2)
        with self.assertRaises(MappingError):
            net.read(2 * PAGE_WORDS)
        with self.assertRaises(MappingError):
            net.write(2 * PAGE_WORDS, 1)
        self.assertIsNone(net.enqueue_read(2 * PAGE_WORDS))
        self.assertIsNone(net.enqueue_write(2 * PAGE_WORDS, 1))
        self.assertEqual(net.subsystem.pending_requests, 0)
        self.assertEqual(net.subsystem.pending_stores, 0)
        self.assertEqual(net.subsystem.refused["protected"], 2)

        net.subsystem.write_raw(2 * PAGE_WORDS, 9)
        request_id = net.enqueue_read(2 * PAGE_WORDS, operand=False)
        completion = net.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual((completion.status, completion.raw), (STATUS_OK, 9))
        report = net.report()
        self.assertGreater(report["equivalence_compared"], 0)
        self.assertGreater(report["nand_compared"], 0)
        self.assertEqual(report["mismatch_count"], 0)

    def test_late_protection_is_compared_at_grant(self):
        net = new_netlist()
        net.subsystem.write_raw(0, 0x33)
        request_id = net.enqueue_read(0)
        net.set_protected(0)
        completion = net.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual((completion.status, completion.raw),
                         (STATUS_PROTECTED, None))
        self.assertIs(net.last_outputs["grant_read"], Logic.ONE)
        self.assertIs(net.last_outputs["publish_store"], Logic.ZERO)
        self.assertEqual(net.report()["mismatch_count"], 0)

    def test_refresh_priority_and_stall_vectors(self):
        net = MemoryArbiterNetlist(config=MemoryArbiterConfig(
            refresh_interval_ticks=1000, refresh_duration_ticks=3,
            cpu_duration_ticks=1, queue_capacity=8))
        request_id = net.enqueue_read(9)
        self.assertTrue(net.request_refresh())
        self.assertIsNone(net.tick())
        self.assertEqual(net.subsystem.arbiter.last_grant.kind, REFRESH)
        self.assertIs(net.last_outputs["grant_refresh"], Logic.ONE)
        self.assertIs(net.last_outputs["grant_request"], Logic.ZERO)
        self.assertEqual(net.last_expected["stall_cpu"], 1)
        self.assertEqual(net.subsystem.pending_requests, 1)

        net.tick()
        self.assertEqual(net.subsystem.arbiter.cpu_stalls, 2)
        self.assertEqual(net.subsystem.arbiter.refresh_stalls, 0)
        self.assertIs(net.last_outputs["idle"], Logic.ZERO)

        net.tick()
        self.assertEqual(net.subsystem.arbiter.cpu_stalls, 3)
        self.assertEqual(net.subsystem.arbiter.refresh_stalls, 0)
        self.assertEqual(net.subsystem.pending_requests, 1)

        completion = net.tick()
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual((completion.start_tick, completion.done_tick), (3, 4))
        self.assertEqual(net.subsystem.arbiter.refresh_grants, 1)
        self.assertGreaterEqual(net.subsystem.arbiter.stalls, 3)
        report = net.report()
        self.assertGreaterEqual(report["nand_compared"], 4 * len(OUTPUT_BITS))
        self.assertEqual(report["mismatch_count"], 0)

    def test_busy_refresh_stall_vector(self):
        net = MemoryArbiterNetlist(config=MemoryArbiterConfig(
            refresh_interval_ticks=1000, refresh_duration_ticks=2,
            cpu_duration_ticks=1, queue_capacity=4))
        self.assertTrue(net.request_refresh())
        self.assertIsNone(net.tick())
        self.assertTrue(net.request_refresh())
        self.assertIsNone(net.tick())
        self.assertEqual(net.subsystem.arbiter.refresh_stalls, 1)
        self.assertEqual(net.last_expected["stall_refresh"], 1)
        self.assertIs(net.last_outputs["stall_refresh"], Logic.ONE)
        self.assertIs(net.last_outputs["grant_refresh"], Logic.ZERO)
        self.assertIs(net.last_outputs["idle"], Logic.ZERO)
        self.assertEqual(net.report()["mismatch_count"], 0)

    def test_periodic_refresh_wins_and_keeps_the_request(self):
        net = new_netlist(refresh_interval_ticks=2)
        first_id = net.enqueue_read(1)
        first = net.tick()
        self.assertEqual((first.request_id, first.kind), (first_id, "read"))
        second_id = net.enqueue_read(2)
        self.assertIsNone(net.tick())
        self.assertEqual(net.subsystem.arbiter.last_grant.kind, REFRESH)
        self.assertEqual(net.subsystem.pending_requests, 1)
        second = net.tick()
        self.assertEqual((second.request_id, second.address),
                         (second_id, 2))
        self.assertEqual(net.report()["mismatch_count"], 0)

    def test_dma_and_cpu_share_one_fifo_in_order(self):
        net = new_netlist()
        net.set_page(5, 9)
        write_id = net.enqueue_write(5 * PAGE_WORDS + 3, 0x44, source=CPU)
        read_id = net.dma_read(5 * PAGE_WORDS + 3)
        dma_write_id = net.dma_write(5 * PAGE_WORDS + 4, 0x55)
        last_read_id = net.enqueue_read(5 * PAGE_WORDS + 4)

        first = net.tick()
        self.assertIs(net.last_outputs["grant_cpu"], Logic.ONE)
        self.assertIs(net.last_outputs["grant_dma"], Logic.ZERO)
        self.assertIs(net.last_outputs["grant_write"], Logic.ONE)
        self.assertIs(net.last_outputs["publish_store"], Logic.ONE)
        second = net.tick()
        self.assertIs(net.last_outputs["grant_dma"], Logic.ONE)
        self.assertIs(net.last_outputs["grant_read"], Logic.ONE)
        self.assertIs(net.last_outputs["publish_store"], Logic.ZERO)
        third = net.tick()
        self.assertIs(net.last_outputs["grant_dma"], Logic.ONE)
        self.assertIs(net.last_outputs["grant_write"], Logic.ONE)
        self.assertIs(net.last_outputs["publish_store"], Logic.ONE)
        fourth = net.tick()

        self.assertEqual([item.request_id for item in
                          (first, second, third, fourth)],
                         [write_id, read_id, dma_write_id, last_read_id])
        self.assertEqual([item.source for item in
                          (first, second, third, fourth)],
                         [CPU, DMA, DMA, CPU])
        self.assertEqual([item.raw for item in
                          (first, second, third, fourth)],
                         [0x44, 0x44, 0x55, 0x55])
        self.assertEqual(net.memory.read_raw(9 * PAGE_WORDS + 3), 0x44)
        self.assertEqual(net.memory.read_raw(9 * PAGE_WORDS + 4), 0x55)
        report = net.report()
        self.assertEqual(report["published_writes"], 2)
        self.assertEqual(report["mismatch_count"], 0)

    def test_advance_reports_only_completions_and_compares_each_tick(self):
        net = new_netlist()
        request_id = net.enqueue_read(4)
        completions = net.advance(3)
        self.assertEqual([item.request_id for item in completions], [request_id])
        self.assertEqual(net.subsystem.arbiter.now, 3)
        self.assertEqual(net.report()["mismatch_count"], 0)

    def test_store_target_is_frozen_and_published_once(self):
        net = new_netlist()
        net.set_page(3, 9)
        physical = 9 * PAGE_WORDS + 4
        self.assertEqual(net.memory.read_raw(physical), 0)
        request_id = net.enqueue_write(3 * PAGE_WORDS + 4, 0x55)
        self.assertEqual(net.subsystem.pending_stores, 1)
        self.assertEqual(net.memory.read_raw(physical), 0)

        net.set_page(3, 10)
        completion = net.drain()[0]
        self.assertEqual(completion.request_id, request_id)
        self.assertEqual(completion.physical, physical)
        self.assertIs(net.last_outputs["publish_store"], Logic.ONE)
        self.assertEqual(net.memory.read_raw(physical), 0x55)
        self.assertEqual(net.memory.read_raw(10 * PAGE_WORDS + 4), 0)

        net.tick()
        self.assertIs(net.last_outputs["publish_store"], Logic.ZERO)
        self.assertEqual(net.memory.read_raw(physical), 0x55)
        report = net.report()
        self.assertEqual(report["published_writes"], 1)
        self.assertEqual(report["mismatch_count"], 0)

    def test_queue_and_store_overflow_refuse_only_the_new_request(self):
        net = new_netlist(queue_capacity=2, store_capacity=1)
        self.assertEqual(net.enqueue_read(0), 1)
        self.assertEqual(net.enqueue_write(1, 7), 2)
        self.assertIsNone(net.enqueue_read(2))
        self.assertEqual(net.subsystem.last_refusal["reason"], QUEUE_FULL)
        self.assertEqual(net.subsystem.pending_requests, 2)
        self.assertEqual(net.subsystem.pending_stores, 1)

        completions = net.drain()
        self.assertEqual([item.request_id for item in completions], [1, 2])
        self.assertEqual([item.raw for item in completions], [0, 7])
        self.assertEqual(net.memory.read_raw(1), 7)

        self.assertEqual(net.enqueue_write(3, 8), 3)
        self.assertIsNone(net.enqueue_write(4, 9))
        self.assertEqual(net.subsystem.last_refusal["reason"], STORE_FULL)
        self.assertEqual(net.subsystem.pending_requests, 1)
        self.assertEqual(net.subsystem.pending_stores, 1)
        self.assertEqual([item.request_id for item in net.drain()], [3])
        self.assertEqual(net.memory.read_raw(3), 8)
        self.assertEqual(net.report()["mismatch_count"], 0)

    def test_random_mixed_requests_have_no_loss_and_keep_fifo_order(self):
        rng = random.Random(606)
        requests = []
        for _ in range(24):
            kind = "read" if rng.randrange(2) else "write"
            address = rng.randrange(1 << 15)
            source = DMA if rng.randrange(3) == 0 else CPU
            raw = rng.randrange(1 << 50) if kind == "write" else None
            requests.append((kind, address, source, raw))
        writes = sum(1 for kind, _, _, _ in requests if kind == "write")

        net = new_netlist(queue_capacity=len(requests),
                          refresh_interval_ticks=5, store_capacity=writes)
        expected_ids = []
        expected_raws = {}
        for index, (kind, address, source, raw) in enumerate(requests, 1):
            if kind == "write":
                request_id = net.enqueue_write(address, raw, source=source)
            else:
                request_id = net.enqueue_read(address, source=source)
                expected_raws[index] = net.memory.read_math(address)
            self.assertEqual(request_id, index)
            expected_ids.append(request_id)

        completions = net.drain()
        self.assertEqual([item.request_id for item in completions],
                         expected_ids)
        self.assertEqual(len({item.request_id for item in completions}),
                         len(requests))
        for completion in completions:
            self.assertEqual(completion.status, STATUS_OK)
            if completion.kind == "read":
                self.assertEqual(completion.raw,
                                 expected_raws[completion.request_id])
        self.assertEqual(net.subsystem.pending_requests, 0)
        self.assertEqual(net.subsystem.pending_stores, 0)
        self.assertGreaterEqual(net.subsystem.arbiter.refresh_grants, 1)
        report = net.report()
        self.assertEqual(report["published_writes"], writes)
        self.assertEqual(report["mismatch_count"], 0)

    def test_reset_clears_controller_and_keeps_storage_and_mapping(self):
        net = new_netlist()
        net.set_page(2, 5)
        net.subsystem.write_raw(5 * PAGE_WORDS, 0x123)
        net.set_protected(3)
        write_id = net.enqueue_write(2 * PAGE_WORDS + 1, 0x77)
        net.enqueue_read(5 * PAGE_WORDS)
        self.assertTrue(net.request_refresh())
        net.tick()
        self.assertEqual(net.subsystem.pending_requests, 2)
        self.assertEqual(net.subsystem.pending_stores, 1)

        net.reset()
        report = net.report()
        self.assertEqual(net.subsystem.arbiter.grants, 0)
        self.assertEqual(net.subsystem.arbiter.stalls, 0)
        self.assertEqual(net.subsystem.completions, ())
        self.assertIsNone(net.subsystem.completion(write_id))
        self.assertEqual(report["pending_requests"], 0)
        self.assertEqual(report["pending_stores"], 0)
        self.assertEqual(net.memory.read_raw(5 * PAGE_WORDS + 1), 0)
        self.assertEqual(net.memory.read_raw(5 * PAGE_WORDS), 0x123)
        self.assertEqual(net.mapping.pages[2], 5)
        self.assertTrue(net.mapping.is_protected(3))
        self.assertEqual(report["mismatch_count"], 0)

        self.assertEqual(net.enqueue_read(5 * PAGE_WORDS), 1)
        self.assertEqual(net.drain()[0].raw, 0x123)
        self.assertEqual(net.report()["mismatch_count"], 0)


class WrongFastRead(MemorySubsystemEquivalence):
    """Inject a wrong observation without changing the subsystem result."""

    def _observe_read_math(self, address, operand=True):
        value = super()._observe_read_math(address, operand)
        return value ^ 1 if address == 42 and operand else value


class WrongGrantNetlist(MemoryArbiterNetlist):
    """Corrupt only the NAND input view, never the canonical subsystem."""

    def _before_inputs(self):
        inputs, report, match = super()._before_inputs()
        corrupted = dict(inputs)
        corrupted["busy"] = 1 - corrupted["busy"]
        return corrupted, report, match


class MismatchRecordTests(unittest.TestCase):
    def test_equivalence_mismatch_is_reported_not_substituted(self):
        eq = WrongFastRead(config=quiet_config())
        net = MemoryArbiterNetlist(equivalence=eq)
        eq.subsystem.write_raw(42, 0x55)
        self.assertEqual(net.read(42), 0x55)
        report = net.report()
        self.assertEqual(report["mismatch_count"], 1)
        record = report["mismatches"][0]
        self.assertEqual(record["source"], "equivalence")
        self.assertEqual(record["operation"], "equivalence.read")
        self.assertEqual(record["address"], 42)
        self.assertEqual(record["actual"], ["ok", 0x55])
        self.assertEqual(record["expected"], ["ok", 0x54])
        self.assertEqual(net.memory.read_raw(42), 0x55)
        json.dumps(report)

    def test_nand_decision_mismatch_is_recorded_with_inputs(self):
        net = WrongGrantNetlist(config=quiet_config())
        net.enqueue_read(3)
        completion = net.tick()
        self.assertIsNotNone(completion)
        self.assertIs(net.last_outputs["grant_request"], Logic.ZERO)
        self.assertEqual(net.last_expected["grant_request"], 1)

        report = net.report()
        self.assertGreaterEqual(report["nand_mismatch_count"], 1)
        self.assertGreater(report["equivalence_compared"], 0)
        record = next(item for item in report["mismatches"]
                      if item["source"] == "nand" and
                      item["operation"] == "tick.grant_request")
        self.assertEqual(record["expected"], 1)
        self.assertEqual(record["actual"], 0)
        self.assertEqual(record["tick"], 0)
        self.assertEqual(record["inputs"]["requests_waiting"], 1)
        self.assertEqual(net.subsystem.completions[0].request_id, 1)
        json.dumps(report)


if __name__ == "__main__":
    unittest.main()
