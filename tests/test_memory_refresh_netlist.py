"""Targeted tests for the observe-only memory refresh NAND network."""
import itertools
import json
import random
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from memory_refresh import (  # noqa: E402
    DEFAULT_BANKS, DEFAULT_QUEUE_CAPACITY, DEFAULT_REFRESH_DURATION_TICKS,
    DEFAULT_REFRESH_INTERVAL_TICKS, DEFAULT_ROWS_PER_BANK, READ, REFRESH,
    TIMING_STATUS, WORDS, WRITE, MemoryArbiter, MemoryArbiterConfig,
)
from memory_refresh_netlist import (  # noqa: E402
    ASSUMPTIONS, BANK_BITS, BLOCK, CPU, DMA, INDEX_BITS, OUTPUT_BITS, PART,
    ROW_BITS, SCHEMA, UNMODELLED, MemoryRefreshNetlist, build_circuit,
    control_inputs, evaluate_control, reference_control, resources,
)
from netlist import Logic  # noqa: E402


def quiet_config(refresh_duration_ticks=1, queue_capacity=16):
    """Periodic refresh far away; explicit refresh requests are still allowed."""
    return MemoryArbiterConfig(
        refresh_interval_ticks=255,
        refresh_duration_ticks=refresh_duration_ticks,
        cpu_duration_ticks=1,
        queue_capacity=queue_capacity,
    )


class RecordingNetlist(MemoryRefreshNetlist):
    """Keep only observations of already-delegated ticks, never shadow state."""

    def __init__(self, config=None):
        super().__init__(config)
        self.observed = []

    def tick(self):
        grant = super().tick()
        self.observed.append((grant, dict(self.last_outputs)))
        return grant


class WrongInputsNetlist(MemoryRefreshNetlist):
    """Corrupt only the NAND input view, never the canonical arbiter."""

    def _before_inputs(self):
        inputs, report, tag = super()._before_inputs()
        corrupted = dict(inputs)
        corrupted["busy"] = 1 - corrupted["busy"]
        return corrupted, report, tag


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

        net = MemoryRefreshNetlist()
        report = resources()
        self.assertEqual(report["nand_gates"], len(first.gates))
        self.assertEqual(report["packages"], (len(first.gates) + 3) // 4)
        self.assertEqual(report["unused_nand_sections"],
                         report["packages"] * 4 - report["nand_gates"])
        self.assertEqual(report["part"], PART)
        self.assertEqual(report["sections_per_package"], 4)
        self.assertGreater(report["depth"], 0)
        self.assertEqual(net.resources(), report)
        self.assertEqual(net.resources()["nand_gates"], len(first.gates))
        self.assertEqual(len(first.inputs), len(second.inputs))

    def test_exhaustive_control_vectors_match_reference(self):
        circuit = build_circuit()
        counter_values = (0, 1, 2, 63, 64, 65, 255)
        checked = 0
        case = 0
        for counter, interval in itertools.product(counter_values, repeat=2):
            for bits in itertools.product((0, 1), repeat=5):
                kwargs = dict(zip(
                    ("manual_request", "busy", "requests_waiting",
                     "head_is_write", "head_is_dma"), bits))
                kwargs.update(
                    refresh_counter=counter, interval=interval,
                    refresh_index=(0, 63, 64, 511)[case % 4],
                    head_bank=(0, 3, 7)[case % 3],
                    head_row=(0, 31, 63)[case % 3])
                actual = circuit.evaluate(control_inputs(**kwargs))
                expected = reference_control(**kwargs)
                for name in OUTPUT_BITS:
                    self.assertEqual(int(actual[name].value), expected[name],
                                     (kwargs, name, actual[name], expected[name]))
                    checked += 1
                case += 1
        self.assertEqual(checked, 7 * 7 * 32 * len(OUTPUT_BITS))

    def test_counter_boundary_is_explicit(self):
        low = evaluate_control(refresh_counter=63, interval=64)
        high = evaluate_control(refresh_counter=64, interval=64)
        self.assertIs(low["interval_reached"], Logic.ZERO)
        self.assertIs(low["refresh_due"], Logic.ZERO)
        self.assertIs(high["interval_reached"], Logic.ONE)
        self.assertIs(high["refresh_due"], Logic.ONE)
        manual = evaluate_control(refresh_counter=0, manual_request=1)
        self.assertIs(manual["refresh_due"], Logic.ONE)
        self.assertIs(manual["interval_reached"], Logic.ZERO)

    def test_unknown_levels_are_not_silently_zeroed(self):
        unknown = evaluate_control(manual_request=1, requests_waiting=1,
                                   x_level="manual_request")
        for name in ("refresh_due", "grant_refresh", "grant_request",
                     "grant_cpu", "stall", "idle"):
            self.assertIs(unknown[name], Logic.X, name)
        self.assertIs(unknown["grant_dma"], Logic.ZERO)
        self.assertIs(unknown["interval_reached"], Logic.ZERO)

        z_busy = evaluate_control(requests_waiting=1, z_level="busy")
        for name in ("grant_request", "grant_cpu", "stall", "idle"):
            self.assertIs(z_busy[name], Logic.X, name)
        self.assertIs(z_busy["grant_dma"], Logic.ZERO)
        self.assertIs(z_busy["grant_refresh"], Logic.ZERO)
        self.assertIs(z_busy["interval_reached"], Logic.ZERO)
        self.assertNotIn(Logic.Z, z_busy.values())

    def test_unsupported_vectors_are_refused_not_skipped(self):
        with self.assertRaises(ValueError):
            control_inputs(head_is_write="X")
        with self.assertRaises(ValueError):
            control_inputs(refresh_counter=256)
        with self.assertRaises(ValueError):
            control_inputs(refresh_index=1 << INDEX_BITS)
        with self.assertRaises(ValueError):
            control_inputs(x_level="busy", z_level="busy")
        with self.assertRaises(ValueError):
            control_inputs(x_level="refresh_counter")
        with self.assertRaises(ValueError):
            evaluate_control(interval=256)
        with self.assertRaises(ValueError):
            MemoryRefreshNetlist(MemoryArbiterConfig(
                banks=2, rows_per_bank=2))
        with self.assertRaises(ValueError):
            MemoryRefreshNetlist(MemoryArbiterConfig(
                refresh_interval_ticks=256))
        with self.assertRaises(TypeError):
            MemoryRefreshNetlist(config="defaults")


class GeometryAndPriorityTests(unittest.TestCase):
    def test_default_geometry_is_explicit_and_report_is_stable(self):
        config = MemoryArbiterConfig()
        self.assertEqual((config.banks, config.rows_per_bank),
                         (DEFAULT_BANKS, DEFAULT_ROWS_PER_BANK))
        self.assertEqual(config.refresh_rows, 512)
        self.assertEqual(config.row_words, 64)
        self.assertEqual(config.refresh_interval_ticks,
                         DEFAULT_REFRESH_INTERVAL_TICKS)
        self.assertEqual(config.refresh_duration_ticks,
                         DEFAULT_REFRESH_DURATION_TICKS)
        net = MemoryRefreshNetlist()
        params = net.report()["parameters"]
        self.assertEqual(params["banks"], 8)
        self.assertEqual(params["rows_per_bank"], 64)
        self.assertEqual(params["refresh_rows"], 512)
        self.assertEqual(params["row_words"], 64)
        self.assertEqual(params["refresh_interval_ticks"], 64)
        self.assertEqual(params["refresh_duration_ticks"], 2)
        self.assertEqual(params["cpu_duration_ticks"], 1)
        self.assertEqual(params["queue_capacity"], DEFAULT_QUEUE_CAPACITY)

    def test_refresh_targets_cover_all_eight_banks_and_64_rows(self):
        net = MemoryRefreshNetlist(quiet_config())
        seen = set()
        for index in range(512):
            self.assertTrue(net.request_refresh())
            grant = net.tick()
            self.assertEqual(grant.kind, REFRESH)
            self.assertEqual(grant.refresh_index, index)
            bank, row = divmod(index, 64)
            self.assertEqual((grant.bank, grant.row), (bank, row))
            seen.add((grant.bank, grant.row))
            outputs = net.last_outputs
            for i in range(BANK_BITS):
                self.assertEqual(outputs[f"grant_bank{i}"], (bank >> i) & 1)
                self.assertEqual(outputs[f"next_bank{i}"], (bank >> i) & 1)
            for i in range(ROW_BITS):
                self.assertEqual(outputs[f"grant_row{i}"], (row >> i) & 1)
                self.assertEqual(outputs[f"next_row{i}"], (row >> i) & 1)
        self.assertEqual(len(seen), 512)
        self.assertEqual(net.arbiter.refresh.epoch, 1)
        self.assertEqual(net.report()["mismatches"], [])
        self.assertEqual(net.report()["compared"], 512 * len(OUTPUT_BITS))

    def test_periodic_refresh_at_tick_64_uses_two_ticks(self):
        net = MemoryRefreshNetlist()
        for _ in range(63):
            self.assertIsNone(net.tick())
        self.assertEqual(net.arbiter.refresh_counter, 63)
        grant = net.tick()
        self.assertEqual(grant.kind, REFRESH)
        self.assertEqual((grant.start_tick, grant.done_tick), (63, 65))
        self.assertEqual(net.last_expected["interval_reached"], 1)
        self.assertEqual(net.last_outputs["refresh_due"], 1)
        self.assertEqual(net.last_outputs["grant_refresh"], 1)
        self.assertIsNone(net.tick())  # second tick of the 2-tick refresh
        self.assertEqual(net.last_expected["stall_refresh"], 0)
        self.assertIsNone(net.tick())
        self.assertEqual(net.report()["mismatches"], [])

    def test_manual_refresh_preempts_cpu_then_dma_then_cpu(self):
        net = MemoryRefreshNetlist(quiet_config(refresh_duration_ticks=2))
        self.assertTrue(net.enqueue_read(7, source=CPU))
        first = net.tick()
        self.assertEqual((first.kind, first.address), (READ, 7))
        self.assertEqual(net.last_outputs["grant_cpu"], 1)
        self.assertTrue(net.enqueue_write(8, source=DMA))
        self.assertTrue(net.request_refresh())
        self.assertFalse(net.request_refresh())
        refresh = net.tick()
        self.assertEqual(refresh.kind, REFRESH)
        self.assertEqual(net.last_outputs["grant_refresh"], 1)
        self.assertEqual(net.last_outputs["grant_request"], 0)
        self.assertEqual(net.last_expected["stall_cpu"], 1)
        self.assertEqual(net.arbiter.pending_cpu, 1)

        self.assertIsNone(net.tick())
        self.assertEqual(net.last_outputs["stall_cpu"], 1)
        self.assertEqual(net.last_outputs["idle"], 0)
        dma = net.tick()
        self.assertEqual((dma.kind, dma.address), (WRITE, 8))
        self.assertEqual(net.last_outputs["grant_dma"], 1)
        self.assertEqual(net.last_outputs["grant_cpu"], 0)
        self.assertEqual(net.last_outputs["grant_write"], 1)
        self.assertEqual(net.report()["mismatches"], [])

    def test_idle_is_not_a_stall(self):
        net = MemoryRefreshNetlist(quiet_config())
        for _ in range(3):
            self.assertIsNone(net.tick())
            self.assertEqual(net.last_outputs["idle"], 1)
            self.assertEqual(net.last_outputs["stall"], 0)
        self.assertEqual(net.arbiter.stalls, 0)
        self.assertEqual(net.arbiter.now, 3)

    def test_address_boundaries_and_locate_are_not_data(self):
        net = MemoryRefreshNetlist(quiet_config())
        expected = {0: (0, 0), 7: (7, 0), 8: (0, 0), 511: (7, 0),
                    512: (0, 1), WORDS - 1: (7, 63)}
        for address, location in expected.items():
            self.assertEqual(net.locate(address), location)
        for address in (0, WORDS - 1):
            self.assertTrue(net.enqueue_read(address))
            grant = net.tick()
            self.assertEqual((grant.bank, grant.row), net.locate(address))
            self.assertEqual(net.last_outputs["grant_read"], 1)
        for address in (-1, WORDS, 1.0, True, "0", None):
            with self.assertRaises((TypeError, ValueError)):
                net.enqueue_read(address)
        with self.assertRaises(ValueError):
            net.enqueue("fetch", 0)
        self.assertEqual(net.arbiter.pending_cpu, 0)
        self.assertEqual(net.report()["mismatches"], [])


class FifoAndNoLossTests(unittest.TestCase):
    def test_pseudorandom_mixed_requests_keep_fifo_order_and_no_loss(self):
        rng = random.Random(606)
        requests = []
        for _ in range(24):
            kind = READ if rng.randrange(2) else WRITE
            address = rng.randrange(WORDS)
            source = DMA if rng.randrange(3) == 0 else CPU
            requests.append((kind, address, source))
        writes = sum(1 for kind, _, _ in requests if kind == WRITE)

        net = RecordingNetlist(MemoryArbiterConfig(
            refresh_interval_ticks=5, refresh_duration_ticks=1,
            cpu_duration_ticks=1, queue_capacity=len(requests)))
        for kind, address, source in requests:
            self.assertTrue(net.enqueue(kind, address, source=source))
        grants = net.drain()
        self.assertEqual(net.arbiter.pending_cpu, 0)
        self.assertEqual(net.report()["source_labels"], 0)
        self.assertGreaterEqual(net.arbiter.refresh_grants, 1)

        observed = [(grant, outputs) for grant, outputs in net.observed
                    if grant is not None and grant.kind != REFRESH]
        self.assertEqual(len(observed), len(requests))
        self.assertEqual([grant for grant in grants if grant.kind != REFRESH],
                         [grant for grant, _ in observed])
        for (grant, outputs), (kind, address, source) in zip(observed, requests):
            self.assertEqual((grant.kind, grant.address), (kind, address))
            self.assertEqual((grant.bank, grant.row), net.locate(address))
            self.assertEqual(outputs["grant_cpu" if source == CPU
                                    else "grant_dma"], 1)
            self.assertEqual(outputs["grant_read" if kind == READ
                                    else "grant_write"], 1)
        self.assertEqual(net.arbiter.cpu_grants, len(requests))
        self.assertEqual(net.arbiter.read_grants + net.arbiter.write_grants,
                         len(requests))
        self.assertEqual(writes + sum(1 for kind, _, _
                                      in requests if kind == READ),
                         len(requests))
        self.assertEqual(net.arbiter.grants, len(grants))
        report = net.report()
        self.assertEqual(report["compared"], len(net.observed) *
                         len(OUTPUT_BITS))
        self.assertEqual(report["mismatches"], [])

    def test_queue_overflow_rejects_only_the_new_request(self):
        net = MemoryRefreshNetlist(quiet_config(queue_capacity=2))
        self.assertTrue(net.enqueue_read(10, source=CPU))
        self.assertTrue(net.enqueue_write(11, source=DMA))
        self.assertFalse(net.enqueue_read(12))
        self.assertEqual(net.arbiter.rejected_enqueues, 1)
        self.assertEqual(net.arbiter.pending_cpu, 2)
        self.assertEqual(net.report()["source_labels"], 2)
        grants = net.drain()
        self.assertEqual([(grant.kind, grant.address) for grant in grants],
                         [(READ, 10), (WRITE, 11)])
        self.assertEqual(net.arbiter.pending_cpu, 0)
        self.assertEqual(net.report()["mismatches"], [])

    def test_source_label_divergence_is_an_explicit_refusal(self):
        net = MemoryRefreshNetlist(quiet_config())
        self.assertTrue(net.enqueue_read(4))
        # Inject a canonical-only entry to prove labels are checked, not guessed.
        self.assertTrue(net.arbiter.enqueue_read(99))
        before = net.arbiter.report()
        with self.assertRaises(RuntimeError):
            net.tick()
        after = net.arbiter.report()
        self.assertEqual(after["now_tick"], before["now_tick"])
        self.assertEqual(after["pending_cpu"], before["pending_cpu"])
        self.assertEqual(net.report()["compared"], 0)

    def test_reset_clears_private_state_but_retains_audit(self):
        net = MemoryRefreshNetlist(quiet_config(refresh_duration_ticks=2))
        self.assertTrue(net.enqueue_read(5))
        self.assertTrue(net.request_refresh())
        refresh = net.tick()
        self.assertEqual(refresh.kind, REFRESH)
        self.assertTrue(net.enqueue_write(6, source=DMA))
        self.assertIsNone(net.tick())  # second tick of refresh
        cpu = net.tick()
        self.assertEqual((cpu.kind, cpu.address), (READ, 5))
        self.assertEqual(net.tick().kind, WRITE)
        before_reset = net.report()
        self.assertGreater(before_reset["compared"], 0)

        net.reset()
        self.assertEqual(net.arbiter.now, 0)
        self.assertEqual(net.arbiter.pending_cpu, 0)
        self.assertEqual(net.arbiter.grants, 0)
        self.assertEqual(net.arbiter.stalls, 0)
        self.assertEqual(net.arbiter.refresh_index, 0)
        self.assertEqual(net.arbiter.busy, False)
        self.assertEqual(net.report()["source_labels"], 0)
        self.assertEqual(net.report()["compared"], before_reset["compared"])
        self.assertEqual(net.report()["mismatches"], [])

        self.assertTrue(net.enqueue_read(2))
        self.assertEqual(net.tick().kind, READ)
        self.assertEqual(net.arbiter.cpu_grants, 1)

    def test_caller_config_and_external_arbiter_are_never_mutated(self):
        config = quiet_config(refresh_duration_ticks=2, queue_capacity=3)
        snapshot = asdict(config)
        external = MemoryArbiter(config)
        external.enqueue_read(1)
        external_snapshot = external.report()
        net = MemoryRefreshNetlist(config)
        self.assertTrue(net.enqueue_read(1, source=DMA))
        self.assertTrue(net.request_refresh())
        net.tick()
        net.tick()
        net.tick()
        self.assertEqual(asdict(config), snapshot)
        self.assertEqual(external.report(), external_snapshot)
        self.assertFalse(hasattr(net, "memory"))
        self.assertFalse(hasattr(net, "bank"))
        self.assertFalse(hasattr(net, "shadow_queue"))


class MismatchRecordTests(unittest.TestCase):
    def test_corrupted_input_records_mismatch_without_changing_canonical_grant(self):
        net = WrongInputsNetlist(quiet_config())
        self.assertTrue(net.enqueue_read(3))
        grant = net.tick()
        self.assertEqual((grant.kind, grant.address), (READ, 3))
        self.assertEqual(net.arbiter.grants, 1)
        self.assertEqual(net.arbiter.cpu_grants, 1)
        self.assertEqual(net.arbiter.pending_cpu, 0)
        self.assertEqual(net.last_outputs["grant_request"], 0)
        self.assertEqual(net.last_expected["grant_request"], 1)

        report = net.report()
        self.assertGreaterEqual(len(report["mismatches"]), 1)
        record = next(item for item in report["mismatches"]
                      if item["field"] == "grant_request")
        self.assertEqual(record["operation"], "tick.grant_request")
        self.assertEqual(record["tick"], 0)
        self.assertEqual(record["inputs"]["busy"], 1)
        self.assertEqual(record["expected"], 1)
        self.assertEqual(record["actual"], 0)
        json.dumps(report)


class ReportTests(unittest.TestCase):
    def test_schema_flags_unmodelled_and_determinism(self):
        net = MemoryRefreshNetlist()
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["block"], BLOCK)
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(any("RAS/CAS" in item for item in report["unmodelled"]))
        self.assertTrue(any("K565RU5 passport" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("logical" in item for item in report["assumptions"]))
        self.assertEqual(report["assumptions"], list(ASSUMPTIONS))
        self.assertEqual(report["unmodelled"], list(UNMODELLED))
        for key in ("nand_gates", "packages", "depth", "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        self.assertTrue(report["no_second_memory"])
        json.dumps(report)
        self.assertEqual(report, net.report())

    def test_export_json_is_create_only(self):
        net = MemoryRefreshNetlist()
        net.enqueue_read(1)
        net.tick()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "nested" / "report.json"
            self.assertEqual(net.export_json(target), target)
            first = target.read_text(encoding="utf-8")
            self.assertEqual(json.loads(first)["schema"], SCHEMA)
            with self.assertRaises(FileExistsError):
                net.export_json(target)
            self.assertEqual(target.read_text(encoding="utf-8"), first)


if __name__ == "__main__":
    unittest.main()
