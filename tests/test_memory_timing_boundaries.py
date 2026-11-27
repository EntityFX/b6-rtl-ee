"""B1..B13 contract vectors for the RAS/CAS/refresh phase layer."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from memory_refresh import READ, WRITE  # noqa: E402
from memory_timing_model import (  # noqa: E402
    ACCESS_SEQUENCE, BLOCKERS, EVENTS, NS_FIELDS, REFRESH_SEQUENCE, SCHEMA,
    TIMING_STATUS, VERIFIED, MemoryTimingConfig, MemoryTimingDiagnostic,
    MemoryTimingModel, bank_of, row_of,
)


def make_model(refresh_interval_ticks=1000, queue_capacity=16):
    return MemoryTimingModel(MemoryTimingConfig(
        refresh_interval_ticks=refresh_interval_ticks,
        queue_capacity=queue_capacity))


def named(model, name):
    return [event for event in model.events if event.name == name]


def phase_names(model):
    return [event.name for event in model.events
            if event.name in ("ras", "cas", "data", "precharge")]


class TimingBoundaryTests(unittest.TestCase):
    def test_b1_bank_and_row_boundaries(self):
        model = make_model()
        vectors = (
            (0, 0, 0), (7, 7, 0), (8, 0, 0), (15, 7, 0),
            (511, 7, 0), (512, 0, 1), (32767, 7, 63),
        )
        for address, bank, row in vectors:
            with self.subTest(address=address):
                self.assertEqual(bank_of(address), bank)
                self.assertEqual(row_of(address), row)
                model.submit("cpu", READ, address)
                self.assertEqual(model.step().name, "grant")
                self.assertEqual((model.active.bank, model.active.row),
                                 (bank, row))
                model.reset()
        with self.assertRaises(MemoryTimingDiagnostic) as caught:
            model.submit("cpu", READ, 32768)
        self.assertEqual(caught.exception.event.name, "domain_conflict")
        self.assertIsNone(model.active)

    def test_b2_access_phase_sequence_for_read_and_write(self):
        model = make_model()
        model.submit("cpu", READ, 9)
        names = [model.step().name for _ in range(6)]
        self.assertEqual(names, ["grant", "ras", "cas", "data", "precharge",
                                 "complete"])
        self.assertEqual(phase_names(model), list(ACCESS_SEQUENCE))
        self.assertEqual(model.snapshot()["phase"], "idle")

        write_model = make_model()
        write_model.submit("cpu", WRITE, 10)
        self.assertEqual([write_model.step().name for _ in range(4)],
                         ["grant", "ras", "cas", "data"])
        self.assertEqual(write_model.drive_data(1).name, "data_driven")
        self.assertEqual([write_model.step().name for _ in range(2)],
                         ["precharge", "complete"])

    def test_b3_refresh_ras_only_sequence(self):
        model = make_model()
        self.assertTrue(model.request_refresh())
        names = [model.step().name for _ in range(4)]
        self.assertEqual(names, ["refresh_grant", "ras", "precharge",
                                 "refresh_complete"])
        self.assertEqual(phase_names(model), list(REFRESH_SEQUENCE))
        self.assertEqual(named(model, "cas"), [])
        self.assertEqual(named(model, "data"), [])
        self.assertIsNone(model.active)

    def test_b4_refresh_wins_over_cpu_and_dma(self):
        model = make_model()
        model.submit("cpu", READ, 1)
        model.submit("dma", WRITE, 2)
        self.assertEqual(model.step().name, "grant")
        self.assertEqual([event.name for event in model.advance(5)],
                         ["ras", "cas", "data", "precharge", "complete"])

        model.request_refresh()
        self.assertFalse(model.probe_grant("cpu"))
        self.assertFalse(model.probe_grant("dma"))
        self.assertEqual(len(named(model, "arbitration_conflict")), 2)
        self.assertEqual(model.step().name, "refresh_grant")
        self.assertEqual([event.name for event in model.advance(3)],
                         ["ras", "precharge", "refresh_complete"])
        self.assertGreaterEqual(
            model.report()["arbiter"]["cpu_stalls"], 1)
        self.assertEqual(model.step().name, "grant")
        granted = [event for event in model.events
                   if event.name in ("grant", "refresh_grant")]
        self.assertEqual([event.source for event in granted],
                         ["cpu", "refresh", "dma"])

    def test_b5_refresh_does_not_preempt_an_active_cas(self):
        model = make_model()
        model.submit("cpu", READ, 3)
        self.assertEqual(model.step().name, "grant")
        self.assertEqual(model.step().name, "ras")
        self.assertEqual(model.step().name, "cas")
        model.request_refresh()
        self.assertFalse(model.probe_grant("refresh"))
        self.assertTrue(named(model, "refresh_stall"))
        self.assertEqual(model.step().name, "data")
        self.assertEqual([event.name for event in model.advance(2)],
                         ["precharge", "complete"])
        self.assertEqual(model.step().name, "refresh_grant")
        self.assertEqual([event.name for event in model.advance(3)],
                         ["ras", "precharge", "refresh_complete"])
        self.assertEqual(phase_names(model), list(ACCESS_SEQUENCE)
                         + list(REFRESH_SEQUENCE))

    def test_b6_cpu_and_dma_share_one_fifo_without_mapping(self):
        model = make_model()
        model.submit("cpu", READ, 4)
        model.submit("dma", WRITE, 5)
        grant_event = model.step()
        self.assertEqual(grant_event.name, "grant")
        self.assertEqual(grant_event.source, "cpu")
        self.assertIn("address_domain=physical", grant_event.detail)
        self.assertEqual([event.name for event in model.advance(5)],
                         ["ras", "cas", "data", "precharge", "complete"])
        self.assertEqual(model.step().name, "grant")
        self.assertEqual(model.step().source, "dma")
        grants = [event for event in model.events if event.name == "grant"]
        self.assertEqual([event.source for event in grants], ["cpu", "dma"])
        for forbidden in ("translate", "page", "mapping", "store"):
            self.assertNotIn(forbidden, [event.name for event in model.events])

    def test_b7_setup_and_hold_address_ordering(self):
        model = make_model()
        request_id = model.submit("cpu", READ, 6)
        self.assertEqual(model.step().name, "grant")
        self.assertEqual(model.set_address(request_id, 514, field="row").name,
                         "address_update")
        self.assertEqual(model.active.address, 514)
        self.assertEqual(model.step().name, "ras")
        with self.assertRaises(MemoryTimingDiagnostic) as row_conflict:
            model.set_address(request_id, 516, field="row")
        self.assertEqual(row_conflict.exception.event.name, "hold_conflict")
        self.assertEqual(model.active.address, 514)
        self.assertEqual(model.step().name, "cas")
        with self.assertRaises(MemoryTimingDiagnostic) as column_conflict:
            model.set_address(request_id, 518, field="column")
        self.assertEqual(column_conflict.exception.event.name, "hold_conflict")
        self.assertEqual(model.active.address, 514)
        self.assertIn("hold_ns=None", column_conflict.exception.event.detail)

    def test_b8_phase_order_conflicts(self):
        model = make_model()
        request_id = model.submit("cpu", READ, 7)
        model.step()
        with self.assertRaises(MemoryTimingDiagnostic) as early_cas:
            model.force_phase(request_id, "cas")
        self.assertEqual(early_cas.exception.event.name, "phase_conflict")
        self.assertEqual(model.active.phase, "idle")
        self.assertEqual(model.step().name, "ras")
        with self.assertRaises(MemoryTimingDiagnostic) as early_data:
            model.force_phase(request_id, "data")
        self.assertEqual(early_data.exception.event.name, "phase_conflict")
        self.assertEqual(model.step().name, "cas")
        with self.assertRaises(MemoryTimingDiagnostic) as early_precharge:
            model.force_phase(request_id, "precharge")
        self.assertEqual(early_precharge.exception.event.name, "phase_conflict")
        self.assertEqual(model.active.phase, "cas")
        self.assertEqual(phase_names(model), ["ras", "cas"])
        self.assertEqual(len(named(model, "phase_conflict")), 3)

    def test_b9_overlap_does_not_issue_a_second_grant(self):
        model = make_model()
        model.submit("cpu", READ, 8)
        self.assertEqual(model.step().name, "grant")
        model.submit("dma", WRITE, 9)
        self.assertEqual(len(named(model, "overlap_conflict")), 1)
        self.assertEqual([event.name for event in model.advance(5)],
                         ["ras", "cas", "data", "precharge", "complete"])
        self.assertEqual(len(named(model, "grant")), 1)
        self.assertEqual(model.step().name, "grant")
        self.assertEqual(len(named(model, "grant")), 2)

    def test_b10_queue_overflow_is_explicit(self):
        model = make_model(queue_capacity=2)
        self.assertIsNotNone(model.submit("cpu", READ, 1))
        self.assertIsNotNone(model.submit("dma", WRITE, 2))
        self.assertIsNone(model.submit("cpu", READ, 3))
        self.assertEqual(len(named(model, "queue_full")), 1)
        self.assertEqual(model.report()["arbiter"]["pending_cpu"], 2)
        self.assertEqual(len(named(model, "request")), 2)

    def test_b11_data_window_and_publication_boundaries(self):
        model = make_model()
        request_id = model.submit("cpu", WRITE, 10)
        self.assertEqual(model.step().name, "grant")
        self.assertFalse(model.snapshot()["bank_available"])
        self.assertEqual(model.step().name, "ras")
        self.assertFalse(model.snapshot()["data_ready"])
        with self.assertRaises(MemoryTimingDiagnostic) as outside:
            model.drive_data(request_id)
        self.assertEqual(outside.exception.event.name, "data_window_conflict")
        self.assertEqual(model.step().name, "cas")
        self.assertFalse(model.snapshot()["data_ready"])
        self.assertEqual(model.step().name, "data")
        self.assertTrue(model.snapshot()["data_ready"])
        self.assertEqual(model.drive_data(request_id).name, "data_driven")
        self.assertFalse(model.can_publish(request_id))
        self.assertEqual(model.step().name, "precharge")
        self.assertFalse(model.snapshot()["data_ready"])
        self.assertFalse(model.snapshot()["bank_available"])
        self.assertFalse(model.can_publish(request_id))
        self.assertEqual(model.step().name, "complete")
        self.assertTrue(model.snapshot()["bank_available"])
        self.assertTrue(model.can_publish(request_id))
        self.assertEqual(model.snapshot()["reference"],
                         "model-only; C# ns values not compared")

    def test_b12_report_has_no_numeric_ns_or_verified_claim(self):
        model = make_model()
        report = model.report()
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(TIMING_STATUS, "unknown")
        self.assertIs(VERIFIED, False)
        self.assertIs(report["verified"], False)
        self.assertEqual(set(report["passport_values"]), set(NS_FIELDS))
        self.assertTrue(all(value is None
                            for value in report["passport_values"].values()))
        self.assertIsNone(report["clock_period_ns"])
        self.assertIsNone(report["refresh_period_ns"])
        self.assertTrue(report["blockers"])
        self.assertEqual(report["blockers"], list(BLOCKERS))
        self.assertTrue(set(EVENTS))

        text = json.dumps(report, ensure_ascii=False)
        self.assertIsNone(re.search(r"\b\d+(?:\.\d+)?\s*ns\b", text,
                                    re.IGNORECASE))
        self.assertIn('"verified": false', text)
        for field in NS_FIELDS:
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    MemoryTimingConfig(**{field: 100})

    def test_b13_reset_aborts_the_active_phase(self):
        model = make_model()
        request_id = model.submit("cpu", READ, 11)
        self.assertEqual(model.step().name, "grant")
        self.assertEqual(model.step().name, "ras")
        self.assertEqual(model.active.phase, "ras")
        model.reset()
        self.assertEqual(model.events[-1].name, "reset_abort")
        self.assertEqual(model.events[-1].phase, "ras")
        self.assertIsNone(model.active)
        self.assertEqual(model.snapshot()["phase"], "idle")
        self.assertTrue(model.snapshot()["bank_available"])
        self.assertFalse(model.can_publish(request_id))
        self.assertEqual(named(model, "complete"), [])
        self.assertEqual(model.report()["arbiter"]["pending_cpu"], 0)


if __name__ == "__main__":
    unittest.main()
