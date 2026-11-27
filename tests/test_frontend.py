import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from frontend import (  # noqa: E402
    FetchUnit, IssueStage, Latch, PackageNetlist,
    build_halfword_circuit, build_kh_circuit,
)
from netlist import Logic, build_adder, bus_inputs, bus_value  # noqa: E402
from sequential import ArithmeticCommandBuffer, ArithmeticPipeline  # noqa: E402


def halfword_inputs(word, half):
    inputs = bus_inputs("word", 48, word)
    inputs["half"] = half
    return inputs


def kh_inputs(k, h, branch, address):
    inputs = bus_inputs("k", 15, k)
    inputs["h"] = h
    inputs["branch"] = branch
    inputs.update(bus_inputs("branch_addr", 15, address))
    return inputs


def h_next_of(outputs):
    level = outputs["h_next"]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError("unknown h_next")
    return 1 if level is Logic.ONE else 0


class FetchTests(unittest.TestCase):
    def test_left_then_right_half_and_next_word(self):
        memory = {5: (0x123456 << 24) | 0xABCDEF, 6: 0}
        unit = FetchUnit()
        unit.branch(5)
        self.assertEqual(unit.step(lambda a: memory[a]), 0x123456)
        self.assertEqual(unit.half, 1)
        self.assertEqual(unit.step(lambda a: memory[a]), 0xABCDEF)
        self.assertEqual((unit.k, unit.half), (6, 0))

    def test_fetch_is_not_cached(self):
        value = 1 << 24
        unit = FetchUnit()
        unit.branch(0)
        self.assertEqual(unit.fetch(lambda _: value), 1)
        value = 2 << 24
        self.assertEqual(unit.fetch(lambda _: value), 2)

    def test_branch_and_stop(self):
        unit = FetchUnit()
        unit.branch(0o777)
        self.assertEqual((unit.k, unit.half), (0o777, 0))
        unit.stop()
        self.assertIsNone(unit.fetch(lambda _: 0))

    def test_invalid_addresses_and_words(self):
        unit = FetchUnit()
        with self.assertRaises(ValueError):
            unit.branch(1 << 15)
        with self.assertRaises(ValueError):
            unit.fetch(lambda _: 1 << 48)


class FetchGateTests(unittest.TestCase):
    def test_halfword_network_truth_table_and_ports(self):
        circuit = build_halfword_circuit()
        self.assertEqual(
            set(circuit.inputs),
            {f"word{i}" for i in range(48)} | {"half"})
        self.assertEqual(
            set(circuit.outputs), {f"half{i}" for i in range(24)})
        words = (
            0,
            (1 << 48) - 1,
            (0x123456 << 24) | 0xABCDEF,
            (0x800000 << 24) | 0x000001,
            (0xFFFFFF << 24) | 0x000000,
        )
        for word in words:
            upper = bus_value(circuit.evaluate(halfword_inputs(word, 0)), "half", 24)
            lower = bus_value(circuit.evaluate(halfword_inputs(word, 1)), "half", 24)
            self.assertEqual(upper, (word >> 24) & 0xFFFFFF)
            self.assertEqual(lower, word & 0xFFFFFF)
        self.assertEqual(bus_value(circuit.evaluate(
            halfword_inputs(0x123456 << 24 | 0xABCDEF, 0)), "half", 24), 0x123456)
        self.assertEqual(bus_value(circuit.evaluate(
            halfword_inputs(0x123456 << 24 | 0xABCDEF, 1)), "half", 24), 0xABCDEF)

    def test_halfword_unknown_select_is_not_zero(self):
        circuit = build_halfword_circuit()
        outputs = circuit.evaluate(halfword_inputs((1 << 48) - 1, "X"))
        for i in range(24):
            self.assertIs(outputs[f"half{i}"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "half", 24)
        # With both candidate bits zero the four-state NAND still resolves to a
        # real zero even for an unknown select; that is not a coerced X.
        zeros = circuit.evaluate(halfword_inputs(0, "X"))
        self.assertTrue(all(level is Logic.ZERO
                            for level in zeros.values()))

    def test_kh_network_transitions(self):
        circuit = build_kh_circuit()
        cases = (
            (0, 0, 0, 0, (0, 1)),
            (0, 1, 0, 0, (1, 0)),
            (1, 1, 0, 0, (2, 0)),
            (0x7FFF, 1, 0, 0, (0, 0)),
            (0x7FFE, 1, 0, 0, (0x7FFF, 0)),
            (1234, 0, 0, 999, (1234, 1)),
            (1234, 0, 1, 777, (777, 0)),
            (1234, 1, 1, 777, (777, 0)),
            (0x7FFF, 0, 1, 0, (0, 0)),
        )
        for k, h, branch, address, expected in cases:
            outputs = circuit.evaluate(kh_inputs(k, h, branch, address))
            actual = (bus_value(outputs, "k_next", 15), h_next_of(outputs))
            self.assertEqual(actual, expected,
                             msg=f"k={k} h={h} branch={branch} addr={address}")

    def test_kh_unknown_h_is_not_zero(self):
        circuit = build_kh_circuit()
        outputs = circuit.evaluate(kh_inputs(0, "X", 0, 0))
        self.assertIs(outputs["h_next"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "k_next", 15)
        with self.assertRaises(ValueError):
            h_next_of(outputs)

    def test_fetch_gate_matches_fetch_for_both_halves(self):
        unit = FetchUnit()
        words = (
            0,
            (1 << 48) - 1,
            (0x123456 << 24) | 0xABCDEF,
            (0xFFFFFF << 24) | 0x000000,
            (0x000000 << 24) | 0xFFFFFF,
        )
        for position in (0, 1, 0x7FFE, 0x7FFF):
            unit.branch(position)
            for half in (0, 1):
                unit.half = half
                for word in words:
                    expected = unit.fetch(lambda _: word)
                    actual = unit.fetch_gate(word)
                    self.assertEqual(actual, expected)
                    self.assertEqual((unit.k, unit.half), (position, half))
        unit.half = 0
        unit.stop()
        self.assertIsNone(unit.fetch_gate((1 << 48) - 1))

    def test_fetch_gate_does_not_turn_unknown_into_zero(self):
        unit = FetchUnit()
        unit.half = "X"
        with self.assertRaises(ValueError):
            unit.fetch_gate((1 << 48) - 1)
        with self.assertRaises(ValueError):
            unit.fetch_gate(1 << 48)

    def test_next_state_gate_matches_advance_and_branch(self):
        unit = FetchUnit()
        for k in (0, 1, 2, 0x3FFE, 0x7FFE, 0x7FFF):
            for half in (0, 1):
                unit.k, unit.half = k, half
                for branch, address in (
                        (False, 0), (True, 0), (True, 1),
                        (True, 0x7FFE), (True, 0x7FFF)):
                    before = (unit.k, unit.half)
                    predicted = unit.next_state_gate(branch, address)
                    self.assertEqual((unit.k, unit.half), before)
                    if branch:
                        unit.branch(address)
                    else:
                        unit.advance()
                    self.assertEqual(predicted, (unit.k, unit.half))
                    unit.k, unit.half = before
        with self.assertRaises(ValueError):
            unit.next_state_gate(True, 1 << 15)

    def test_verify_covers_vectors_and_restores_state(self):
        unit = FetchUnit()
        unit.branch(0x7FFE)
        unit.advance()
        unit.stop()
        snapshot = (unit.k, unit.half, unit.halted)
        report = unit.verify(samples=32)
        self.assertGreater(report["checked"], 0)
        self.assertEqual(report["checked"], report["vectors"])
        self.assertEqual(report["halfword_gates"], 73)
        self.assertEqual(report["next_state_gates"], 230)
        self.assertEqual((unit.k, unit.half, unit.halted), snapshot)

    def test_resources_and_packages(self):
        unit = FetchUnit()
        report = unit.resources()
        self.assertEqual(report["halfword"],
                         {"nand_gates": 73, "packages": 19, "max_logic_depth": 3})
        self.assertEqual(report["next_state"],
                         {"nand_gates": 230, "packages": 58, "max_logic_depth": 38})
        self.assertEqual(report["nand_gates"], 303)
        self.assertEqual(report["packages"], 77)
        self.assertEqual(report["unused_nand_sections"], 5)
        self.assertEqual(report["max_logic_depth"], 38)
        self.assertEqual(unit.packages.gate_location(72), ("U19", 1))
        with self.assertRaises(IndexError):
            unit.packages.gate_location(73)


class PipelineTests(unittest.TestCase):
    def test_latch_explicit_valid(self):
        latch = Latch()
        with self.assertRaises(RuntimeError):
            latch.take()
        latch.offer(7)
        with self.assertRaises(RuntimeError):
            latch.offer(8)
        self.assertEqual(latch.take(), 7)
        latch.clear()

    def test_issue_stage_uses_bak_capacity(self):
        issue = IssueStage(ArithmeticPipeline(ArithmeticCommandBuffer(capacity=2)))
        self.assertTrue(issue.accept(1))
        self.assertTrue(issue.accept(2))
        self.assertFalse(issue.accept(3))
        issue.pipeline.grant_permission()
        self.assertTrue(issue.prepare(True))
        self.assertTrue(issue.start())
        self.assertEqual(issue.retire(), 1)

    def test_package_assignment_is_exact(self):
        netlist = build_adder(15)
        packages = PackageNetlist(netlist, sections_per_package=4)
        report = packages.report()
        self.assertEqual(report["packages"], 34)
        self.assertEqual(report["unused_sections"], 1)
        self.assertEqual(packages.gate_location(0), ("U1", 1))
        self.assertEqual(packages.gate_location(4), ("U2", 1))
        with self.assertRaises(IndexError):
            packages.gate_location(135)


if __name__ == "__main__":
    unittest.main()
