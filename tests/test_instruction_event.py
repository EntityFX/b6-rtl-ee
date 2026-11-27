import json
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))

import besm6tape as bt  # noqa: E402
from address_unit import build_address_circuit  # noqa: E402
from alu_block import ALU_WIDTH, build_alu_circuit  # noqa: E402
from decode_block import build_decode_circuit  # noqa: E402
from frontend import build_kh_circuit  # noqa: E402
from instruction_event import (  # noqa: E402
    InstructionEvent, InstructionEventUnit, SUPPORTED_OPS, STAGES,
    StageTiming, UnsupportedInstruction, Write, register_bank,
    step_instruction, supported_operations,
)
from timing import GateTiming  # noqa: E402

MASK15 = 0x7FFF
MASK48 = (1 << 48) - 1


def encode_half(name, addr=0, reg=0):
    addr &= MASK15
    reg &= 0xF
    if name in bt.SHORT:
        op = bt.SHORT.index(name)
        half = (reg << 20) | (op << 12) | (addr & 0xFFF)
        if addr & 0x7000:
            half |= 1 << 18
        return half & 0xFFFFFF
    if name in bt.LONG:
        op = (bt.LONG.index(name) << 3) << 12
        return ((reg << 20) | (1 << 19) | op | addr) & 0xFFFFFF
    raise KeyError(name)


def timing_for_all(gates_per_stage=1.0, source="test-declared"):
    circuits = {
        "decode": build_decode_circuit(),
        "address": build_address_circuit(),
        "alu": build_alu_circuit(ALU_WIDTH),
        "kh": build_kh_circuit(),
    }
    return {
        stage: [GateTiming(gates_per_stage, source=source)
                for _ in circuit.gates]
        for stage, circuit in circuits.items()
    }


class InstructionEventTests(unittest.TestCase):
    def setUp(self):
        self.bank = register_bank()

    # ── control / decode ────────────────────────────────────────────────────
    def test_vjm_fields_ea_return_address_and_next_kh(self):
        self.bank.clock({
            ("K", 0): 0o1000,
            ("H", 0): 0,
            ("M3", 0): 0o40,
            ("C", 0): 0o7,
            ("ApplyC", 0): 1,
            ("A", 0): 0o777,
            ("R", 0): 0o12,
        })
        before = self.bank.snapshot()
        event = InstructionEventUnit(self.bank).step(
            encode_half("vjm", 0o2000, 3))

        self.assertIsInstance(event, InstructionEvent)
        self.assertEqual(event.name, "vjm")
        self.assertEqual((event.addr, event.reg, event.is_long),
                         (0o2000, 3, True))
        self.assertEqual(event.kind, "control")
        self.assertEqual(event.address_field, (0o2000 + 0o7) & MASK15)
        self.assertEqual(event.ea, (0o2000 + 0o40 + 0o7) & MASK15)
        self.assertEqual(event.jump, (0o2000 + 0o7) & MASK15)
        self.assertEqual((event.next_k, event.next_h),
                         (event.jump, 0))
        self.assertEqual(event.writes, (Write("M", 3, 0o1001),))
        self.assertIsNone(event.alu_result)
        self.assertTrue(event.apply_c_in)
        self.assertEqual(event.apply_c_after, 0)
        self.assertEqual(self.bank.snapshot(), before)

    def test_short_address_uses_bit_18(self):
        self.bank.clock({("C", 0): 0o5, ("ApplyC", 0): 1})
        event = InstructionEventUnit(self.bank).step(
            encode_half("xta", 0o7000, 2), operand=1)
        self.assertFalse(event.is_long)
        self.assertEqual(event.addr, 0o7000)
        self.assertEqual(event.ea, (0o7000 + 0o5) & MASK15)

    def test_vjm_through_m0_does_not_write_index_zero(self):
        self.bank.clock({("K", 0): 0o77, ("C", 0): 0,
                         ("ApplyC", 0): 0})
        event = InstructionEventUnit(self.bank).step(
            encode_half("vjm", 0o2000, 0))
        self.assertEqual(event.jump, 0o2000)
        # M0 is wiring, so there is no writable index cell to update.
        self.assertEqual(event.writes, ())

    def test_xtr_sets_mode_from_operand_field(self):
        self.bank.clock({("R", 0): 0o7, ("C", 0): 0, ("ApplyC", 0): 0})
        operand = (0x2A << 41) | 0o12345
        event = InstructionEventUnit(self.bank).step(
            encode_half("xtr", 0o100, 2), operand=operand)
        self.assertEqual(event.name, "xtr")
        self.assertEqual(event.r_in, 0o7)
        self.assertEqual(event.r_next, 0x2A & 0x3F)
        self.assertEqual(event.writes, (Write("R", 0, 0x2A),))
        self.assertIsNone(event.alu_result)
        self.assertIsNone(event.jump)
        self.assertEqual(event.r_in, 0o7)  # bank was not written

    # ── simple arithmetic / transfers ───────────────────────────────────────
    def test_simple_alu_add_and_sub_through_the_adder(self):
        self.bank.clock({("A", 0): 100, ("M2", 0): 5,
                         ("C", 0): 0, ("ApplyC", 0): 0})
        unit = InstructionEventUnit(self.bank)

        add = unit.step(encode_half("a+x", 0o300, 2), operand=7)
        self.assertEqual(add.ea, 0o305)
        self.assertEqual(add.alu_op, "add")
        self.assertEqual(add.alu_result, 107)
        self.assertEqual(add.writes, (Write("A", 0, 107),))

        sub = unit.step(encode_half("a-x", 0o300, 2), operand=7)
        self.assertEqual(sub.alu_op, "sub")
        self.assertEqual(sub.alu_result, 93)
        self.assertEqual(sub.writes, (Write("A", 0, 93),))

    def test_alu_wraps_to_48_bits(self):
        self.bank.clock({("A", 0): MASK48, ("C", 0): 0, ("ApplyC", 0): 0})
        event = InstructionEventUnit(self.bank).step(
            encode_half("a+x", 0o10, 0), operand=1)
        self.assertEqual(event.alu_result, 0)
        # The 52-bit adder did not overflow; the 48-bit accumulator wrapped.
        self.assertEqual(event.alu_carry, 0)
        self.assertEqual(event.writes, (Write("A", 0, 0),))

    def test_xta_transfers_operand_and_ita_transfers_index(self):
        self.bank.clock({("M5", 0): 0o321, ("C", 0): 0, ("ApplyC", 0): 0})
        unit = InstructionEventUnit(self.bank)

        xta = unit.step(encode_half("xta", 0o500, 1), operand=0o123456)
        self.assertEqual(xta.alu_op, "pass")
        self.assertEqual(xta.alu_result, 0o123456)
        self.assertEqual(xta.writes, (Write("A", 0, 0o123456),))

        ita = unit.step(encode_half("ita", 0o5, 0))
        self.assertEqual(ita.ea, 0o5)
        self.assertEqual(ita.alu_result, 0o321)
        self.assertEqual(ita.writes, (Write("A", 0, 0o321),))

    # ── four-state operand boundary ─────────────────────────────────────────
    def test_x_and_z_operands_are_not_coerced_to_zero(self):
        unit = InstructionEventUnit(self.bank)
        for level in ("X", "Z"):
            with self.subTest(level=level):
                event = unit.step(encode_half("xta", 0o20, 0), operand=level)
                self.assertIsNone(event.operand)
                self.assertIsNone(event.alu_result)
                self.assertNotEqual(event.alu_result, 0)
                self.assertIn("operand", event.unknown)
                self.assertIn("alu_result", event.unknown)
                self.assertEqual(event.writes, ())
                self.assertIsNone(event.report()["operand"])

    def test_x_operand_marks_alu_circuit_outputs_unknown(self):
        self.bank.clock({("A", 0): 5})
        event = InstructionEventUnit(self.bank).step(
            encode_half("a+x", 0o20, 0), operand="X")
        self.assertIsNone(event.alu_result)
        self.assertIsNone(event.alu_carry)
        self.assertTrue(any(name.startswith("alu.") for name in event.unknown))

    # ── unsupported mnemonics ───────────────────────────────────────────────
    def test_unsupported_instructions_raise_explicitly(self):
        before = self.bank.snapshot()
        unit = InstructionEventUnit(self.bank)
        for name in ("stop", "uj", "a*x", "aax", "*74"):
            with self.subTest(name=name):
                with self.assertRaises(UnsupportedInstruction) as caught:
                    unit.step(encode_half(name, 0o100, 1))
                self.assertIn(name, str(caught.exception))
        self.assertEqual(self.bank.snapshot(), before)

    def test_stack_pop_form_is_explicitly_unsupported(self):
        self.bank.clock({("M15", 0): 0o100, ("C", 0): 0,
                         ("ApplyC", 0): 0})
        with self.assertRaises(UnsupportedInstruction) as caught:
            InstructionEventUnit(self.bank).step(
                encode_half("xta", 0, 15), operand=1)
        self.assertIn("stack-pop", str(caught.exception))

    def test_supported_set_is_explicit(self):
        self.assertEqual(supported_operations(), SUPPORTED_OPS)
        self.assertEqual(set(SUPPORTED_OPS),
                         {"a+x", "a-x", "ita", "vjm", "xta", "xtr"})

    # ── timing policy ───────────────────────────────────────────────────────
    def test_timing_is_unknown_without_supplied_gate_timing(self):
        event = InstructionEventUnit(self.bank).step(
            encode_half("a+x", 0o30, 0), operand=2)
        self.assertEqual(event.timing_status, "unknown")
        self.assertIsNone(event.timing_ns)
        self.assertTrue(all(entry.time_ns is None for entry in event.trace))
        self.assertTrue(all(stage.timing_status == "unknown"
                            for stage in event.stages))
        report = event.report()
        self.assertEqual(report["timing"]["status"], "unknown")
        self.assertIsNone(report["timing"]["ns"])

    def test_supplied_gate_timing_produces_nanoseconds(self):
        timing = timing_for_all(2.0)
        event = InstructionEventUnit(
            self.bank, gate_timing=timing).step(
                encode_half("a+x", 0o30, 0), operand=2)
        self.assertEqual(event.timing_status, "known")
        self.assertIsNotNone(event.timing_ns)
        self.assertGreater(event.timing_ns, 0.0)
        self.assertTrue(all(isinstance(stage, StageTiming)
                            for stage in event.stages))
        self.assertTrue(all(stage.timing_status == "known"
                            for stage in event.stages))
        self.assertTrue(any(entry.time_ns is not None
                            for entry in event.trace))
        expected = sum(stage.horizon_ns for stage in event.stages)
        self.assertAlmostEqual(event.timing_ns, expected)
        self.assertAlmostEqual(event.report()["timing"]["ns"], expected)

    def test_declared_zero_timing_is_known_zero_not_missing(self):
        timing = timing_for_all(0.0, source="declared-zero")
        event = InstructionEventUnit(
            self.bank, gate_timing=timing).step(
                encode_half("xta", 0, 0), operand=0o777)
        self.assertEqual(event.timing_status, "known")
        self.assertEqual(event.timing_ns, 0.0)
        self.assertIsNotNone(event.timing_ns)

    def test_placeholder_source_makes_timing_partial_without_ns(self):
        timing = timing_for_all(1.0)
        timing["kh"][0] = GateTiming(1.0, source="unspecified")
        event = InstructionEventUnit(
            self.bank, gate_timing=timing).step(
                encode_half("a+x", 0, 0), operand=1)
        self.assertEqual(event.timing_status, "partial")
        self.assertIsNone(event.timing_ns)
        self.assertTrue(all(entry.time_ns is None for entry in event.trace))

    def test_gate_timing_must_match_each_stage(self):
        with self.assertRaises(ValueError):
            InstructionEventUnit(
                self.bank, gate_timing={"alu": [GateTiming(1.0)]})
        with self.assertRaises(ValueError):
            InstructionEventUnit(
                self.bank, gate_timing={"nope": [GateTiming(1.0)]})

    # ── report and bank immutability ────────────────────────────────────────
    def test_report_is_json_serializable_and_has_sections(self):
        event = InstructionEvent.run(
            self.bank, encode_half("vjm", 0o200, 0))
        report = event.report()
        for key in ("schema", "halfword", "fields", "ea", "operand", "alu",
                    "mode", "jump", "next", "writes", "apply_c", "trace",
                    "unknown", "timing", "assumptions", "unmodelled"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], "besm6-instruction-event-v1")
        self.assertEqual(report["fields"]["name"], "vjm")
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["timing"]["status"], "unknown")
        json.dumps(report)

    def test_step_never_mutates_the_shared_bank(self):
        self.bank.clock({
            ("A", 0): 0o1234,
            ("K", 0): 0o100,
            ("H", 0): 1,
            ("M2", 0): 0o44,
            ("M5", 0): 0o55,
            ("C", 0): 0o6,
            ("ApplyC", 0): 1,
            ("R", 0): 0o3,
        })
        before = self.bank.snapshot()
        unit = InstructionEventUnit(self.bank)
        events = [
            unit.step(encode_half("vjm", 0o300, 2)),
            unit.step(encode_half("xtr", 0o300, 2), operand=1 << 42),
            unit.step(encode_half("a+x", 0o300, 2), operand=9),
            unit.step(encode_half("a-x", 0o300, 2), operand=9),
            unit.step(encode_half("xta", 0o300, 2), operand=0o777),
            unit.step(encode_half("ita", 0o5, 0)),
        ]
        for event in events:
            self.assertTrue(event.writes)
            self.assertEqual(event.apply_c_after, 0)
        self.assertEqual(self.bank.snapshot(), before)

    def test_step_instruction_convenience_matches_unit(self):
        bank_a = register_bank()
        bank_b = register_bank()
        half = encode_half("a+x", 0o40, 1)
        first = step_instruction(bank_a, half, operand=11)
        second = InstructionEventUnit(bank_b).step(half, operand=11)
        self.assertEqual(first.alu_result, second.alu_result)
        self.assertEqual(first.ea, second.ea)
        self.assertEqual(first.unknown, second.unknown)

    def test_apply_c_zero_excludes_c_from_ea(self):
        self.bank.clock({("M4", 0): 0o20, ("C", 0): 0o17,
                         ("ApplyC", 0): 0, ("K", 0): 1})
        event = InstructionEventUnit(self.bank).step(
            encode_half("vjm", 0o400, 4))
        self.assertEqual(event.address_field, 0o400)
        self.assertEqual(event.ea, 0o420)
        self.assertFalse(event.apply_c_in)

    def test_stage_names_are_stable(self):
        self.assertEqual(STAGES, ("decode", "address", "alu", "kh"))


if __name__ == "__main__":
    unittest.main()
