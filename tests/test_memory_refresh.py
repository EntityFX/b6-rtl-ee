import json
import random
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from memory_refresh import (  # noqa: E402
    DEFAULT_BANKS, DEFAULT_CPU_DURATION_TICKS, DEFAULT_QUEUE_CAPACITY,
    DEFAULT_REFRESH_DURATION_TICKS, DEFAULT_REFRESH_INTERVAL_TICKS,
    DEFAULT_ROWS_PER_BANK, MemoryArbiter, MemoryArbiterConfig, READ, REFRESH,
    RefreshController, TIMING_STATUS, UNMODELLED, WORDS, WRITE)


class ConfigTests(unittest.TestCase):
    def test_defaults_are_deterministic_assumptions(self):
        config = MemoryArbiterConfig()
        self.assertEqual(config.banks, DEFAULT_BANKS)
        self.assertEqual(config.rows_per_bank, DEFAULT_ROWS_PER_BANK)
        self.assertEqual(config.refresh_interval_ticks,
                         DEFAULT_REFRESH_INTERVAL_TICKS)
        self.assertEqual(config.refresh_duration_ticks,
                         DEFAULT_REFRESH_DURATION_TICKS)
        self.assertEqual(config.cpu_duration_ticks, DEFAULT_CPU_DURATION_TICKS)
        self.assertEqual(config.queue_capacity, DEFAULT_QUEUE_CAPACITY)
        self.assertEqual(config.banks * config.rows_per_bank, 512)
        self.assertEqual(config.refresh_rows, 512)
        self.assertEqual(config.row_words, 64)
        self.assertEqual(config.banks * config.rows_per_bank *
                         config.row_words, WORDS)
        self.assertEqual(config, MemoryArbiterConfig())

    def test_invalid_parameters_are_rejected(self):
        for kwargs in ({"banks": 0}, {"rows_per_bank": 0},
                       {"refresh_interval_ticks": 0},
                       {"refresh_duration_ticks": 0},
                       {"cpu_duration_ticks": 0},
                       {"queue_capacity": 0},
                       {"banks": 3}, {"rows_per_bank": 3}):
            with self.assertRaises((TypeError, ValueError)):
                MemoryArbiterConfig(**kwargs)
        with self.assertRaises(TypeError):
            MemoryArbiterConfig(banks=True)  # bool is not accepted as int
        with self.assertRaises(TypeError):
            MemoryArbiterConfig(refresh_interval_ticks=2.5)

    def test_assumptions_and_unmodelled_are_explicit(self):
        config = MemoryArbiterConfig()
        assumptions = config.assumptions()
        self.assertGreaterEqual(len(assumptions), 8)
        self.assertTrue(all(isinstance(item, str) for item in assumptions))
        self.assertTrue(any("logical ticks" in item for item in assumptions))
        self.assertTrue(any("not passport data" in item for item in assumptions))
        self.assertTrue(any("RAS/CAS" in item for item in UNMODELLED))
        self.assertTrue(any("data path" in item for item in UNMODELLED))

    def test_invalid_controller_configuration_type(self):
        with self.assertRaises(TypeError):
            RefreshController(config="defaults")
        with self.assertRaises(TypeError):
            MemoryArbiter(config=1)


class RefreshControllerTests(unittest.TestCase):
    def test_counter_makes_refresh_due(self):
        controller = RefreshController(
            MemoryArbiterConfig(refresh_interval_ticks=3,
                                refresh_duration_ticks=1))
        self.assertFalse(controller.due)
        controller.advance_tick()
        self.assertEqual(controller.ticks_since_refresh, 1)
        self.assertFalse(controller.due)
        controller.advance_tick()
        self.assertEqual(controller.ticks_since_refresh, 2)
        self.assertFalse(controller.due)
        controller.advance_tick()
        self.assertEqual(controller.ticks_since_refresh, 3)
        self.assertTrue(controller.due)

        target = controller.take()
        self.assertEqual((target.index, target.bank, target.row), (0, 0, 0))
        self.assertEqual(controller.ticks_since_refresh, 0)
        self.assertEqual(controller.refresh_index, 1)
        self.assertEqual(controller.grants, 1)
        self.assertFalse(controller.due)

    def test_round_robin_bank_row_and_epoch(self):
        controller = RefreshController(
            MemoryArbiterConfig(banks=2, rows_per_bank=2,
                                refresh_interval_ticks=2,
                                refresh_duration_ticks=1))
        self.assertEqual(controller.total_rows, 4)
        expected = [(0, 0, 0), (1, 0, 1), (2, 1, 0), (3, 1, 1), (0, 0, 0)]
        for want in expected:
            controller.request()
            target = controller.take()
            self.assertEqual((target.index, target.bank, target.row), want)
        self.assertEqual(controller.grants, len(expected))
        self.assertEqual(controller.epoch, 1)
        self.assertEqual(controller.next_target().index, 1)

    def test_manual_request_and_reset(self):
        controller = RefreshController(
            MemoryArbiterConfig(refresh_interval_ticks=8,
                                refresh_duration_ticks=1))
        self.assertTrue(controller.request())
        self.assertFalse(controller.request())  # already requested
        self.assertTrue(controller.due)
        target = controller.take()
        self.assertEqual((target.index, target.bank, target.row), (0, 0, 0))
        self.assertFalse(controller.manual_request)

        controller.reset()
        self.assertEqual(controller.ticks_since_refresh, 0)
        self.assertEqual(controller.refresh_index, 0)
        self.assertEqual(controller.epoch, 0)
        self.assertEqual(controller.grants, 0)
        self.assertFalse(controller.manual_request)
        self.assertFalse(controller.due)

    def test_take_requires_a_due_request(self):
        controller = RefreshController(
            MemoryArbiterConfig(refresh_interval_ticks=5))
        with self.assertRaises(RuntimeError):
            controller.take()


class QueueTests(unittest.TestCase):
    def test_fifo_and_read_write_accounting(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=1000, queue_capacity=3))
        self.assertTrue(arbiter.enqueue_read(10))
        self.assertTrue(arbiter.enqueue_write(20))
        self.assertTrue(arbiter.enqueue_read(30))
        self.assertEqual(arbiter.pending_cpu, 3)
        self.assertEqual(arbiter.pending_reads, 2)
        self.assertEqual(arbiter.pending_writes, 1)
        self.assertEqual(arbiter.pending, 3)

        grants = arbiter.drain()
        self.assertEqual([(grant.kind, grant.address) for grant in grants],
                         [(READ, 10), (WRITE, 20), (READ, 30)])
        self.assertEqual(arbiter.pending_cpu, 0)
        self.assertEqual(arbiter.cpu_grants, 3)
        self.assertEqual(arbiter.read_grants, 2)
        self.assertEqual(arbiter.write_grants, 1)
        self.assertEqual(arbiter.refresh_grants, 0)

    def test_overflow_returns_false_without_dropping_requests(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=1000, queue_capacity=2))
        self.assertTrue(arbiter.enqueue_read(0))
        self.assertTrue(arbiter.enqueue_write(1))
        self.assertFalse(arbiter.enqueue_read(2))
        self.assertEqual(arbiter.rejected_enqueues, 1)
        self.assertEqual(arbiter.pending_cpu, 2)
        self.assertEqual(arbiter.pending_reads, 1)
        self.assertEqual(arbiter.pending_writes, 1)

        grants = arbiter.drain()
        self.assertEqual([(grant.kind, grant.address) for grant in grants],
                         [(READ, 0), (WRITE, 1)])
        self.assertEqual(arbiter.report()["rejected_enqueues"], 1)

    def test_invalid_requests_raise(self):
        arbiter = MemoryArbiter()
        for address in (-1, WORDS, 1.0, True, "0", None):
            with self.assertRaises((TypeError, ValueError)):
                arbiter.enqueue_read(address)
        with self.assertRaises(ValueError):
            arbiter.enqueue("fetch", 0)
        with self.assertRaises(ValueError):
            arbiter.enqueue(None, 0)
        # Boundary addresses are valid and are not counted as rejections.
        self.assertTrue(arbiter.enqueue_read(0))
        self.assertTrue(arbiter.enqueue_write(WORDS - 1))
        self.assertEqual(arbiter.rejected_enqueues, 0)

    def test_no_request_loss_with_interleaved_refresh(self):
        rng = random.Random(606)
        requests = [("read" if rng.randrange(2) else "write",
                     rng.randrange(WORDS)) for _ in range(12)]
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=5, refresh_duration_ticks=1,
            cpu_duration_ticks=1, queue_capacity=len(requests)))
        for kind, address in requests:
            self.assertTrue(arbiter.enqueue(kind, address))

        grants = arbiter.drain(max_ticks=500)
        cpu_grants = [(grant.kind, grant.address)
                      for grant in grants if grant.kind != REFRESH]
        self.assertEqual(cpu_grants, requests)
        self.assertEqual(arbiter.pending_cpu, 0)
        self.assertEqual(arbiter.cpu_grants, len(requests))
        self.assertEqual(arbiter.read_grants + arbiter.write_grants,
                         len(requests))
        self.assertEqual(arbiter.grants, len(grants))
        self.assertGreaterEqual(arbiter.refresh_grants, 1)


class PriorityTests(unittest.TestCase):
    def test_cpu_granted_when_refresh_is_not_due(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=8, refresh_duration_ticks=1))
        self.assertTrue(arbiter.enqueue_read(7))
        grant = arbiter.tick()
        self.assertEqual((grant.kind, grant.address), (READ, 7))
        self.assertEqual((grant.start_tick, grant.done_tick), (0, 1))
        self.assertEqual(arbiter.cpu_grants, 1)
        self.assertEqual(arbiter.refresh_grants, 0)

    def test_refresh_preempts_queued_cpu_when_due(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=2, refresh_duration_ticks=1,
            cpu_duration_ticks=1))
        self.assertTrue(arbiter.enqueue_read(1))
        first = arbiter.tick()  # counter 1: CPU wins
        self.assertEqual((first.kind, first.address), (READ, 1))
        self.assertTrue(arbiter.enqueue_read(2))
        second = arbiter.tick()  # counter 2: refresh wins
        self.assertEqual(second.kind, REFRESH)
        self.assertIsNone(second.address)
        self.assertEqual(second.refresh_index, 0)
        self.assertEqual(arbiter.refresh_grants, 1)
        self.assertEqual(arbiter.pending_cpu, 1)
        self.assertEqual(arbiter.cpu_stalls, 1)
        self.assertEqual(arbiter.stalls, 1)
        third = arbiter.tick()  # counter 1: CPU resumes
        self.assertEqual((third.kind, third.address), (READ, 2))
        self.assertEqual(arbiter.pending_cpu, 0)

    def test_manual_refresh_preempts_cpu(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=64, refresh_duration_ticks=1))
        self.assertTrue(arbiter.enqueue_read(5))
        self.assertTrue(arbiter.request_refresh())
        self.assertFalse(arbiter.request_refresh())  # coalesced request
        grant = arbiter.tick()
        self.assertEqual(grant.kind, REFRESH)
        self.assertEqual(grant.start_tick, 0)
        self.assertEqual(arbiter.pending_cpu, 1)
        self.assertEqual(arbiter.cpu_stalls, 1)
        self.assertEqual(arbiter.refresh_grants, 1)
        cpu = arbiter.tick()
        self.assertEqual((cpu.kind, cpu.address), (READ, 5))

    def test_periodic_refresh_by_counter_without_cpu(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=3, refresh_duration_ticks=1))
        self.assertIsNone(arbiter.tick())
        self.assertIsNone(arbiter.tick())
        self.assertEqual(arbiter.refresh_grants, 0)
        grant = arbiter.tick()
        self.assertEqual(grant.kind, REFRESH)
        self.assertEqual((grant.start_tick, grant.done_tick), (2, 3))
        self.assertEqual(grant.refresh_index, 0)
        self.assertEqual((grant.bank, grant.row), (0, 0))
        self.assertEqual(arbiter.refresh_index, 1)
        self.assertEqual(arbiter.report()["refresh"]["counter_ticks"], 0)
        self.assertEqual(arbiter.stalls, 0)

        self.assertIsNone(arbiter.tick())
        self.assertIsNone(arbiter.tick())
        second = arbiter.tick()
        self.assertEqual(second.kind, REFRESH)
        self.assertEqual(second.start_tick, 5)
        self.assertEqual(second.refresh_index, 1)
        self.assertEqual((second.bank, second.row), (0, 1))


class BusyAndStallTests(unittest.TestCase):
    def test_cpu_duration_blocks_next_grant_and_counts_stall(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=1000, cpu_duration_ticks=2))
        self.assertTrue(arbiter.enqueue_read(10))
        self.assertTrue(arbiter.enqueue_write(11))
        first = arbiter.tick()
        self.assertEqual((first.start_tick, first.done_tick), (0, 2))
        self.assertTrue(arbiter.busy)
        self.assertEqual(arbiter.busy_until, 2)
        self.assertIsNone(arbiter.tick())
        self.assertEqual(arbiter.cpu_stalls, 1)
        self.assertEqual(arbiter.stalls, 1)
        self.assertEqual(arbiter.pending_cpu, 1)
        self.assertEqual(arbiter.pending_writes, 1)
        second = arbiter.tick()
        self.assertEqual((second.kind, second.address), (WRITE, 11))
        self.assertEqual((second.start_tick, second.done_tick), (2, 4))
        self.assertEqual(arbiter.cpu_grants, 2)

    def test_refresh_duration_counts_cpu_stalls(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=1000, refresh_duration_ticks=3,
            cpu_duration_ticks=1))
        self.assertTrue(arbiter.enqueue_read(9))
        self.assertTrue(arbiter.request_refresh())
        refresh = arbiter.tick()
        self.assertEqual(refresh.kind, REFRESH)
        self.assertEqual((refresh.start_tick, refresh.done_tick), (0, 3))
        self.assertIsNone(arbiter.tick())
        self.assertIsNone(arbiter.tick())
        self.assertEqual(arbiter.cpu_stalls, 3)
        self.assertEqual(arbiter.stalls, 3)
        self.assertEqual(arbiter.refresh_stalls, 0)
        cpu = arbiter.tick()
        self.assertEqual((cpu.kind, cpu.address), (READ, 9))
        self.assertEqual((cpu.start_tick, cpu.done_tick), (3, 4))

    def test_refresh_due_during_busy_cpu_counts_refresh_stall(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=2, refresh_duration_ticks=1,
            cpu_duration_ticks=3))
        self.assertTrue(arbiter.enqueue_read(1))
        first = arbiter.tick()
        self.assertEqual((first.kind, first.start_tick, first.done_tick),
                         (READ, 0, 3))
        self.assertTrue(arbiter.busy)
        self.assertIsNone(arbiter.tick())  # counter 2, refresh due, port busy
        self.assertEqual(arbiter.refresh_stalls, 1)
        self.assertEqual(arbiter.cpu_stalls, 0)
        self.assertIsNone(arbiter.tick())  # counter 3, still busy
        self.assertEqual(arbiter.refresh_stalls, 2)
        refresh = arbiter.tick()
        self.assertEqual(refresh.kind, REFRESH)
        self.assertEqual(refresh.start_tick, 3)
        self.assertEqual(arbiter.refresh_stalls, 2)

    def test_idle_ticks_are_not_stalls(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=1000))
        for _ in range(4):
            self.assertIsNone(arbiter.tick())
        self.assertEqual(arbiter.stalls, 0)
        self.assertEqual(arbiter.cpu_stalls, 0)
        self.assertEqual(arbiter.refresh_stalls, 0)
        self.assertEqual(arbiter.now, 4)
        self.assertEqual(arbiter.refresh.ticks_since_refresh, 4)


class ResetTests(unittest.TestCase):
    def test_reset_clears_queue_counters_and_refresh_index(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=4, refresh_duration_ticks=1,
            queue_capacity=2))
        self.assertTrue(arbiter.enqueue_read(0))
        arbiter.tick()
        self.assertTrue(arbiter.enqueue_write(1))
        arbiter.request_refresh()
        arbiter.tick()
        self.assertGreater(arbiter.grants, 0)
        self.assertGreater(arbiter.cpu_stalls, 0)
        self.assertGreater(arbiter.refresh_index, 0)
        self.assertEqual(arbiter.pending_cpu, 1)

        arbiter.reset()
        self.assertEqual(arbiter.now, 0)
        self.assertEqual(arbiter.pending, 0)
        self.assertEqual(arbiter.pending_cpu, 0)
        self.assertFalse(arbiter.busy)
        self.assertEqual(arbiter.busy_until, 0)
        self.assertEqual(arbiter.grants, 0)
        self.assertEqual(arbiter.cpu_grants, 0)
        self.assertEqual(arbiter.read_grants, 0)
        self.assertEqual(arbiter.write_grants, 0)
        self.assertEqual(arbiter.refresh_grants, 0)
        self.assertEqual(arbiter.stalls, 0)
        self.assertEqual(arbiter.cpu_stalls, 0)
        self.assertEqual(arbiter.refresh_stalls, 0)
        self.assertEqual(arbiter.rejected_enqueues, 0)
        self.assertIsNone(arbiter.last_grant)
        self.assertEqual(arbiter.refresh.ticks_since_refresh, 0)
        self.assertEqual(arbiter.refresh.refresh_index, 0)
        self.assertEqual(arbiter.refresh.epoch, 0)
        self.assertFalse(arbiter.refresh_pending)
        self.assertEqual(arbiter.config, MemoryArbiterConfig(
            refresh_interval_ticks=4, refresh_duration_ticks=1,
            queue_capacity=2))

        self.assertTrue(arbiter.enqueue_read(2))
        self.assertEqual(arbiter.tick().kind, READ)
        self.assertEqual(arbiter.cpu_grants, 1)


class BoundsTests(unittest.TestCase):
    def test_address_boundaries_and_logical_locate(self):
        arbiter = MemoryArbiter()
        expected = {0: (0, 0), 7: (7, 0), 8: (0, 0), 511: (7, 0),
                    512: (0, 1), 32767: (7, 63)}
        for address, location in expected.items():
            self.assertEqual(arbiter.locate(address), location)
        for address in range(0, WORDS, 257):
            bank, row = arbiter.locate(address)
            self.assertGreaterEqual(bank, 0)
            self.assertLess(bank, arbiter.config.banks)
            self.assertGreaterEqual(row, 0)
            self.assertLess(row, arbiter.config.rows_per_bank)

    def test_grant_metadata_matches_locate_at_edges(self):
        for address in (0, WORDS - 1):
            arbiter = MemoryArbiter(MemoryArbiterConfig(
                refresh_interval_ticks=1000))
            self.assertTrue(arbiter.enqueue_read(address))
            grant = arbiter.tick()
            self.assertEqual((grant.bank, grant.row),
                             arbiter.locate(address))
            self.assertGreaterEqual(grant.bank, 0)
            self.assertLess(grant.bank, arbiter.config.banks)
            self.assertGreaterEqual(grant.row, 0)
            self.assertLess(grant.row, arbiter.config.rows_per_bank)

    def test_refresh_targets_cover_banks_and_rows_within_bounds(self):
        controller = RefreshController(
            MemoryArbiterConfig(banks=2, rows_per_bank=2,
                                refresh_interval_ticks=2,
                                refresh_duration_ticks=1))
        seen = set()
        for _ in range(controller.total_rows):
            controller.request()
            target = controller.take()
            self.assertGreaterEqual(target.bank, 0)
            self.assertLess(target.bank, 2)
            self.assertGreaterEqual(target.row, 0)
            self.assertLess(target.row, 2)
            seen.add((target.bank, target.row))
        self.assertEqual(seen, {(0, 0), (0, 1), (1, 0), (1, 1)})

    def test_queue_capacity_boundary(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=1000, queue_capacity=1))
        self.assertTrue(arbiter.enqueue_read(0))
        self.assertFalse(arbiter.enqueue_write(1))
        self.assertEqual(arbiter.pending_cpu, 1)
        self.assertEqual(arbiter.rejected_enqueues, 1)

    def test_drain_argument_bounds(self):
        arbiter = MemoryArbiter()
        self.assertEqual(arbiter.drain(), [])
        with self.assertRaises(ValueError):
            arbiter.drain(max_ticks=-1)
        with self.assertRaises(TypeError):
            arbiter.drain(max_ticks=1.0)
        self.assertTrue(arbiter.enqueue_read(0))
        with self.assertRaises(RuntimeError):
            arbiter.drain(max_ticks=0)
        self.assertEqual(arbiter.tick().kind, READ)


class ReportTests(unittest.TestCase):
    def test_fresh_report_has_explicit_unknown_timing(self):
        report = MemoryArbiter().report()
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["words"], WORDS)
        self.assertEqual(report["word_bits"], 50)
        self.assertEqual(report["parameters"]["banks"], DEFAULT_BANKS)
        self.assertEqual(report["parameters"]["rows_per_bank"],
                         DEFAULT_ROWS_PER_BANK)
        self.assertEqual(report["parameters"]["refresh_rows"], 512)
        self.assertEqual(report["parameters"]["row_words"], 64)
        self.assertEqual(report["parameters"]["refresh_interval_ticks"],
                         DEFAULT_REFRESH_INTERVAL_TICKS)
        self.assertEqual(report["parameters"]["refresh_duration_ticks"],
                         DEFAULT_REFRESH_DURATION_TICKS)
        self.assertEqual(report["parameters"]["cpu_duration_ticks"],
                         DEFAULT_CPU_DURATION_TICKS)
        self.assertEqual(report["parameters"]["queue_capacity"],
                         DEFAULT_QUEUE_CAPACITY)
        self.assertEqual(report["now_tick"], 0)
        self.assertFalse(report["busy"])
        self.assertEqual(report["busy_until_tick"], 0)
        self.assertEqual(report["pending"], 0)
        self.assertEqual(report["pending_cpu"], 0)
        self.assertEqual(report["pending_reads"], 0)
        self.assertEqual(report["pending_writes"], 0)
        self.assertFalse(report["refresh_pending"])
        self.assertEqual(report["grants"], 0)
        self.assertEqual(report["cpu_grants"], 0)
        self.assertEqual(report["read_grants"], 0)
        self.assertEqual(report["write_grants"], 0)
        self.assertEqual(report["refresh_grants"], 0)
        self.assertEqual(report["stalls"], 0)
        self.assertEqual(report["cpu_stalls"], 0)
        self.assertEqual(report["refresh_stalls"], 0)
        self.assertEqual(report["rejected_enqueues"], 0)
        self.assertEqual(report["refresh_index"], 0)
        self.assertEqual(report["refresh"]["counter_ticks"], 0)
        self.assertEqual(report["refresh"]["next_index"], 0)
        self.assertEqual(report["refresh"]["next_bank"], 0)
        self.assertEqual(report["refresh"]["next_row"], 0)
        self.assertEqual(report["refresh"]["epoch"], 0)
        self.assertEqual(report["refresh"]["total_rows"], 512)
        self.assertIsNone(report["last_grant"])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["unmodelled"], list(UNMODELLED))

    def test_report_tracks_activity_without_mutating_state(self):
        arbiter = MemoryArbiter(MemoryArbiterConfig(
            refresh_interval_ticks=2, refresh_duration_ticks=1))
        self.assertTrue(arbiter.enqueue_read(5))
        self.assertEqual(arbiter.tick().kind, READ)
        self.assertTrue(arbiter.enqueue_read(6))
        self.assertTrue(arbiter.request_refresh())
        self.assertEqual(arbiter.tick().kind, REFRESH)

        report = arbiter.report()
        self.assertEqual(report["now_tick"], 2)
        self.assertEqual(report["grants"], 2)
        self.assertEqual(report["cpu_grants"], 1)
        self.assertEqual(report["read_grants"], 1)
        self.assertEqual(report["write_grants"], 0)
        self.assertEqual(report["refresh_grants"], 1)
        self.assertEqual(report["stalls"], 1)
        self.assertEqual(report["cpu_stalls"], 1)
        self.assertEqual(report["refresh_stalls"], 0)
        self.assertEqual(report["pending"], 1)
        self.assertEqual(report["pending_cpu"], 1)
        self.assertEqual(report["pending_reads"], 1)
        self.assertEqual(report["refresh_index"], 1)
        self.assertEqual(report["refresh"]["counter_ticks"], 0)
        self.assertEqual(report["refresh"]["next_index"], 1)
        self.assertEqual(report["refresh"]["next_bank"], 0)
        self.assertEqual(report["refresh"]["next_row"], 1)
        self.assertEqual(report["last_grant"]["kind"], REFRESH)
        self.assertIsNone(report["last_grant"]["address"])
        self.assertEqual(report["last_grant"]["refresh_index"], 0)
        self.assertEqual(report["last_grant"]["start_tick"], 1)
        self.assertEqual(report["last_grant"]["done_tick"], 2)

        self.assertEqual(report, arbiter.report())
        json.dumps(report)  # no sets or other non-JSON state

    def test_pending_refresh_is_visible_in_report(self):
        arbiter = MemoryArbiter()
        self.assertTrue(arbiter.request_refresh())
        report = arbiter.report()
        self.assertEqual(report["pending"], 1)
        self.assertEqual(report["pending_cpu"], 0)
        self.assertTrue(report["refresh_pending"])
        self.assertEqual(report["refresh_index"], 0)


if __name__ == "__main__":
    unittest.main()
