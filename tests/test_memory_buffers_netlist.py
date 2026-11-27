"""Targeted tests for the observe-only buffer decision NAND network."""
import itertools
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from address_unit import IntCell  # noqa: E402
from memory_buffers import MASK15, MASK50, MemoryBuffers  # noqa: E402
from memory_buffers_netlist import (  # noqa: E402
    ASSUMPTIONS, BLOCK, CELL_FIELDS, COMPARE_FIELDS_PER_STEP, INVALID_TAG,
    OUTPUT_BITS, PART, RESULT_FIELDS, SCHEMA, UNMODELLED,
    MemoryBuffersNetlist, Operation, UnsupportedBufferCase, build_circuit,
    boundary_operations, control_inputs, directed_operations,
    evaluate_control, pseudorandom_operations, probe, reference_control,
    resources,
)
from netlist import Logic, logic  # noqa: E402
from register_map import RegisterBank  # noqa: E402


def _level(value):
    level = logic(value)
    if level is Logic.ONE:
        return 1
    if level is Logic.ZERO:
        return 0
    return level.name


def _selected_tag(outputs):
    value = 0
    for index in range(15):
        level = _level(outputs[f"selected_tag{index}"])
        if level not in (0, 1):
            raise AssertionError(f"selected_tag{index} is {level!r}")
        if level:
            value |= 1 << index
    return value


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
        self.assertEqual(report["quad_nand_packages"], report["packages"])
        self.assertEqual(report["unused_nand_sections"],
                         report["packages"] * 4 - report["nand_gates"])
        self.assertEqual(report["part"], "K155LA3")
        self.assertEqual(report["sections_per_package"], 4)
        self.assertGreater(report["depth"], 0)
        self.assertEqual(report["max_logic_depth"], report["depth"])
        self.assertEqual(MemoryBuffersNetlist().resources(), report)
        fresh = build_circuit().resources()
        for key in ("nand_gates", "quad_nand_packages",
                    "unused_nand_sections", "max_logic_depth"):
            self.assertEqual(report[key], fresh[key])

    def test_binary_vectors_match_pure_reference(self):
        circuit = build_circuit()
        bas_patterns = (
            (INVALID_TAG,) * 4,
            (0x1234, INVALID_TAG, INVALID_TAG, INVALID_TAG),
            (0x1234, INVALID_TAG, 0x1234, INVALID_TAG),
            (0, 1, 2, 3),
        )
        age_patterns = ((0, 1, 2, 3), (3, 2, 1, 0))
        checked = 0
        for kind, slot, protection, request, ready, tag, bas, ages in (
                itertools.product(
                    range(4), range(4), (0, 1), (0, 1), (0, 1, 3, 15),
                    (0, 0x1234, MASK15 - 1), bas_patterns, age_patterns)):
            kwargs = dict(kind=kind, slot=slot, protection=protection,
                          request=request, ready=ready, tag=tag, bas=bas,
                          ages=ages)
            observed = circuit.evaluate(control_inputs(**kwargs))
            expected = reference_control(**kwargs)
            for name in OUTPUT_BITS:
                self.assertEqual(int(observed[name].value), expected[name],
                                 (kwargs, name, observed[name], expected[name]))
                checked += 1
        self.assertEqual(checked, 4 * 4 * 2 * 2 * 4 * 3 * 4 * 2
                         * len(OUTPUT_BITS))

    def test_boundary_valid_ready_hit_miss_and_conflict(self):
        empty = evaluate_control(bas=(INVALID_TAG,) * 4, tag=0x1234,
                                 ready=15, kind=2)
        self.assertIs(empty["valid_any"], Logic.ZERO)
        self.assertIs(empty["ready_any"], Logic.ONE)
        self.assertIs(empty["hit"], Logic.ZERO)
        self.assertIs(empty["miss"], Logic.ONE)
        self.assertIs(empty["grant"], Logic.ZERO)
        self.assertIs(empty["fail"], Logic.ZERO)

        written = evaluate_control(
            bas=(0x1234, INVALID_TAG, INVALID_TAG, INVALID_TAG),
            tag=0x1234, ready=0b0001, kind=3)
        self.assertIs(written["victim_slot0"], Logic.ONE)
        self.assertIs(written["grant_brs_write"], Logic.ONE)
        self.assertIs(written["replacement"], Logic.ONE)
        self.assertIs(written["valid0"], Logic.ONE)

        hit = evaluate_control(
            bas=(0x1234, INVALID_TAG, INVALID_TAG, INVALID_TAG),
            tag=0x1234, ready=15, kind=2)
        self.assertIs(hit["tag_match0"], Logic.ONE)
        self.assertIs(hit["hit"], Logic.ONE)
        self.assertIs(hit["grant_slot0"], Logic.ONE)
        self.assertEqual(_selected_tag(hit), 0x1234)

        conflict = evaluate_control(
            bas=(0x1234, INVALID_TAG, 0x1234, INVALID_TAG),
            tag=0x1234, ready=15, kind=2)
        self.assertIs(conflict["conflict"], Logic.ONE)
        self.assertIs(conflict["fail"], Logic.ONE)
        self.assertIs(conflict["grant"], Logic.ZERO)
        self.assertIs(conflict["tag_match0"], Logic.ONE)
        self.assertIs(conflict["tag_match2"], Logic.ONE)

        no_ready = evaluate_control(ready=0, kind=2)
        self.assertIs(no_ready["victim_valid"], Logic.ZERO)
        self.assertIs(no_ready["fail"], Logic.ONE)
        self.assertIs(no_ready["stall"], Logic.ONE)

        protected = evaluate_control(protection=1, request=1, kind=2,
                                     ready=15)
        self.assertIs(protected["protection_fault"], Logic.ONE)
        self.assertIs(protected["fail"], Logic.ONE)
        self.assertIs(protected["grant"], Logic.ZERO)

        tie = evaluate_control(
            bas=(1, 2, 3, 4), ages=(1, 1, 1, 1), kind=3, ready=15)
        self.assertIs(tie["victim_slot3"], Logic.ONE)

    def test_x_and_z_are_preserved_and_unknown_inputs_refused(self):
        unknown = evaluate_control(protection=1, ready=15,
                                   x_level="protection")
        self.assertIs(unknown["protection_fault"], Logic.X)
        self.assertIs(unknown["fail"], Logic.X)
        self.assertIn(Logic.X, unknown.values())

        z_ready = evaluate_control(kind=3, z_level="ready0")
        self.assertIs(z_ready["ready_out0"], Logic.Z)
        self.assertIs(z_ready["victim_valid"], Logic.X)
        with self.assertRaises(UnsupportedBufferCase):
            probe(control_inputs(kind=3, z_level="ready0"))
        with self.assertRaises(UnsupportedBufferCase):
            reference_control(x_level="protection")

        bad_vectors = (
            dict(x_level="protection", z_level="busy"),
            dict(x_level="does_not_exist"),
            dict(protection="X"),
            dict(kind=4),
            dict(slot=4),
            dict(tag=1 << 15),
            dict(ready=16),
            dict(ages=(0, 1, 2, 4)),
            dict(bas=(INVALID_TAG,) * 3),
        )
        for kwargs in bad_vectors:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises((ValueError, IndexError)):
                    control_inputs(**kwargs)


class OwnerTests(unittest.TestCase):
    def test_private_instance_is_the_only_cell_owner(self):
        bank = RegisterBank(IntCell)
        external = MemoryBuffers(bank=bank)
        external.write_brch(0, 0x123)
        external.write_brs(1, 0x456, 0x789)
        before = bank.snapshot()

        net = MemoryBuffersNetlist()
        net.verify(random_cases=8)

        self.assertIsNot(net.buffers, external)
        self.assertIsNot(net.buffers.registers, bank)
        self.assertEqual(bank.snapshot(), before)
        self.assertFalse(hasattr(net, "shadow_buffers"))
        self.assertFalse(hasattr(net, "second_cache"))
        self.assertFalse(hasattr(net, "cache"))
        self.assertTrue(net.report()["no_second_buffer"])
        self.assertTrue(net.report()["single_cell_owner"])

        blocks = {"BRCH": "memory.operand",
                  "BRS": "memory.instruction",
                  "BAS": "memory.instruction"}
        identities = {
            id(net.buffers.registers.register(name, slot))
            for name in blocks for slot in range(4)
        }
        self.assertEqual(len(identities), 12)
        for name, block in blocks.items():
            for slot in range(4):
                cell = net.buffers.registers.register(name, slot)
                self.assertIs(cell,
                              net.buffers.registers.blocks[block][name][slot])
                self.assertEqual(cell.value, net.cells()[name][slot])

    def test_reset_commits_through_canonical_writes_and_keeps_audit(self):
        net = MemoryBuffersNetlist()
        net.run(directed_operations())
        self.assertGreater(net.report()["compared"], 0)
        compared = net.report()["compared"]

        net.reset()
        cells = net.cells()
        self.assertEqual(cells["BRCH"], (0,) * 4)
        self.assertEqual(cells["BRS"], (0,) * 4)
        self.assertEqual(cells["BAS"], (INVALID_TAG,) * 4)
        self.assertEqual(net.report()["compared"], compared)
        self.assertEqual(net.report()["mismatches"], [])

        net.step(Operation("brs_read", tag=0x1234))
        self.assertEqual(net.last_outputs["hit"], 0)
        self.assertEqual(net.last_outputs["miss"], 1)

    def test_reserved_empty_tag_is_an_explicit_refusal(self):
        with self.assertRaises(UnsupportedBufferCase):
            Operation("brs_write", tag=INVALID_TAG)
        net = MemoryBuffersNetlist()
        before = net.cells()
        with self.assertRaises(UnsupportedBufferCase):
            Operation("brs_write", tag=INVALID_TAG, raw=1)
        self.assertEqual(net.cells(), before)
        self.assertEqual(net.report()["last_result"], None)


class SequenceTests(unittest.TestCase):
    def test_directed_sequence_covers_grant_hit_eviction_and_failures(self):
        counted = MemoryBuffersNetlist()
        results = counted.run(directed_operations())
        self.assertEqual(results[-1]["raw"], MASK50)

        net = MemoryBuffersNetlist()

        def outputs_at(index):
            net.reset()
            net.run(directed_operations()[:index])
            net.step(directed_operations()[index])
            return dict(net.last_outputs), net.buffers.read_bas(0)

        miss, _ = outputs_at(0)
        self.assertEqual((miss["hit"], miss["miss"], miss["grant"],
                          miss["fail"], miss["stall"]), (0, 1, 0, 0, 1))
        write, tag0 = outputs_at(1)
        self.assertEqual((write["victim_slot0"], write["grant_brs_write"],
                          write["grant"]), (1, 1, 1))
        self.assertEqual(tag0, 0x1234)
        hit, _ = outputs_at(2)
        self.assertEqual((hit["hit"], hit["grant_slot0"],
                          _selected_tag(hit)), (1, 1, 0x1234))
        evict, _ = outputs_at(7)
        self.assertEqual((evict["victim_slot0"], evict["replacement"]), (1, 1))
        gone, _ = outputs_at(8)
        self.assertEqual((gone["hit"], gone["miss"]), (0, 1))
        conflict, _ = outputs_at(11)
        self.assertEqual((conflict["conflict"], conflict["fail"],
                          conflict["grant"]), (1, 1, 0))
        protected, _ = outputs_at(12)
        self.assertEqual((protected["protection_fault"], protected["fail"],
                          protected["grant"]), (1, 1, 0))
        no_ready, _ = outputs_at(13)
        self.assertEqual((no_ready["fail"], no_ready["grant"]), (1, 0))

        report = counted.report()
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["compared"],
                         len(directed_operations()) * COMPARE_FIELDS_PER_STEP)
        self.assertEqual(report["families"]["directed"],
                         len(directed_operations()))

    def test_boundary_tags_words_and_age_ties(self):
        net = MemoryBuffersNetlist()
        results = net.run(boundary_operations())
        self.assertEqual(net.cells()["BRCH"][0], 0)
        self.assertEqual(net.cells()["BRCH"][3], MASK50)
        self.assertEqual(results[2]["raw"], 0)
        self.assertEqual(results[5]["raw"], MASK50)
        self.assertEqual(results[7]["raw"], 0)
        self.assertEqual(results[9]["raw"], MASK50)
        self.assertEqual(net.last_outputs["hit"], 1)

        net.reset()
        net.run(boundary_operations()[:14])
        net.step(boundary_operations()[14])
        self.assertEqual(net.last_outputs["victim_slot3"], 1)
        net.step(boundary_operations()[15])
        self.assertEqual(net.last_outputs["hit"], 1)
        self.assertEqual(net.last_outputs["grant_slot3"], 1)
        self.assertEqual(net.report()["mismatches"], [])

    def test_pseudorandom_verify_is_deterministic_and_mismatch_free(self):
        first = MemoryBuffersNetlist(seed=0xBEEF, random_cases=24)
        second = MemoryBuffersNetlist(seed=0xBEEF, random_cases=24)
        report = first.verify()
        self.assertEqual(report, second.verify())
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["operations"],
                         len(directed_operations()) +
                         len(boundary_operations()) + 24)
        self.assertEqual(report["compared"],
                         report["operations"] * COMPARE_FIELDS_PER_STEP)
        self.assertEqual(report["families"],
                         {"directed": len(directed_operations()),
                          "boundary": len(boundary_operations()),
                          "random": 24})
        self.assertEqual(pseudorandom_operations(0xBEEF, 24),
                         pseudorandom_operations(0xBEEF, 24))
        self.assertNotEqual(pseudorandom_operations(0xBEEF, 24),
                            pseudorandom_operations(0xBEF0, 24))
        with self.assertRaises(ValueError):
            pseudorandom_operations(0, 513)
        with self.assertRaises(ValueError):
            pseudorandom_operations(-1)


class WrongReferenceNetlist(MemoryBuffersNetlist):
    """Corrupt only the expected observation; canonical writes still happen."""

    def expected_decision(self, inputs):
        expected = super().expected_decision(inputs)
        corrupted = dict(expected)
        corrupted["hit"] = 1 - expected["hit"]
        return corrupted


class WrongCellNetlist(MemoryBuffersNetlist):
    """Corrupt only the expected cell value, never the canonical cell."""

    def _expected_cells(self, operation, observed, before, result):
        expected = super()._expected_cells(operation, observed, before, result)
        corrupted = {name: list(values) for name, values in expected.items()}
        corrupted["BRCH"][2] ^= 1
        return {name: tuple(values) for name, values in corrupted.items()}


class MismatchTests(unittest.TestCase):
    def test_write_mismatch_is_recorded_without_substituting_the_write(self):
        net = WrongReferenceNetlist()
        result = net.step(Operation("brs_write", tag=0x1234, raw=0xAA55,
                                    ready=0b0001))
        self.assertEqual(result, {"status": "ok", "slot": 0,
                                  "raw": 0xAA55, "tag": 0x1234})
        self.assertEqual(net.buffers.read_brs(0), 0xAA55)
        self.assertEqual(net.buffers.read_bas(0), 0x1234)

        report = net.report()
        self.assertEqual(report["compared"], COMPARE_FIELDS_PER_STEP)
        self.assertEqual(len(report["mismatches"]), 1)
        record = report["mismatches"][0]
        self.assertEqual(record["field"], "hit")
        self.assertEqual(record["expected"], 1)
        self.assertEqual(record["observed"], 0)
        self.assertEqual(record["operation"], "brs_write")
        self.assertEqual(
            sum(record["inputs"][f"tag{bit}"] << bit for bit in range(15)),
            0x1234)
        self.assertEqual(
            sum(record["inputs"][f"bas0{bit}"] << bit for bit in range(15)),
            INVALID_TAG)
        json.dumps(report)

    def test_cell_expectation_mismatch_keeps_the_canonical_word(self):
        net = WrongCellNetlist()
        net.step(Operation("brch_write", slot=2, raw=MASK50, ready=0b0100))
        self.assertEqual(net.buffers.read_brch(2), MASK50)
        mismatches = net.report()["mismatches"]
        self.assertEqual(len(mismatches), 1)
        record = mismatches[0]
        self.assertEqual(record["field"], "cells.BRCH2")
        self.assertEqual(record["expected"], MASK50 ^ 1)
        self.assertEqual(record["observed"], MASK50)
        self.assertEqual(record["family"], "directed")
        json.dumps(net.report())


class ReportTests(unittest.TestCase):
    def test_schema_flags_resources_unmodelled_and_determinism(self):
        net = MemoryBuffersNetlist()
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified",
                    "operations", "families"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(SCHEMA, "besm6-memory-buffers-netlist-v1")
        self.assertEqual(report["block"], BLOCK)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["assumptions"], list(ASSUMPTIONS))
        self.assertEqual(report["unmodelled"], list(UNMODELLED))
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("nand_gates", "packages", "quad_nand_packages",
                    "unused_nand_sections", "depth", "max_logic_depth"):
            self.assertIn(key, report["resources"])
        self.assertEqual(report["resources"], resources())
        self.assertEqual(report, net.report())

        text = json.dumps(report, ensure_ascii=False)
        for forbidden in ("RAS/CAS", "delay_ns", "MHz", "pinout", " ns"):
            self.assertNotIn(forbidden, text)
        self.assertNotIn("true", text.split('"verified":')[1][:8])

    def test_export_json_is_deterministic_and_create_only(self):
        net = MemoryBuffersNetlist()
        net.verify(random_cases=4)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "nested" / "report.json"
            self.assertEqual(net.export_json(target), target)
            first = target.read_text(encoding="utf-8")
            payload = json.loads(first)
            self.assertEqual(payload["schema"], SCHEMA)
            self.assertEqual(payload["report"], net.report())
            with self.assertRaises(FileExistsError):
                net.export_json(target)
            self.assertEqual(target.read_text(encoding="utf-8"), first)


if __name__ == "__main__":
    unittest.main()
