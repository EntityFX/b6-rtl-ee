from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist import Logic  # noqa: E402
from sequential import (  # noqa: E402
    ArithmeticCommandBuffer, ArithmeticPipeline, DffTiming, GateRegister,
    TimedDff, TimedRegister, build_register_circuit,
)


class DffTests(unittest.TestCase):
    def test_initial_state_is_unknown(self):
        self.assertIs(TimedDff().value(), Logic.X)

    def test_data_is_captured_only_on_edge(self):
        dff = TimedDff(DffTiming(setup_ns=2, hold_ns=1))
        dff.set_data(1, 0)
        self.assertIs(dff.value(), Logic.X)
        self.assertIs(dff.edge(10).q, Logic.ONE)
        self.assertIs(dff.value(), Logic.ONE)

    def test_setup_violation_yields_unknown(self):
        dff = TimedDff(DffTiming(setup_ns=2, hold_ns=1))
        dff.set_data(1, 0)
        result = dff.edge(1)
        self.assertIs(result.q, Logic.X)
        self.assertEqual(result.violations, ("setup",))

    def test_async_set_and_clear(self):
        dff = TimedDff()
        self.assertIs(dff.async_force(True, False, 1).q, Logic.ONE)
        self.assertIs(dff.async_force(False, True, 2).q, Logic.ZERO)
        conflict = dff.async_force(True, True, 3)
        self.assertIs(conflict.q, Logic.X)
        self.assertEqual(conflict.violations, ("async-conflict",))


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.register = TimedRegister(6, DffTiming(setup_ns=2, hold_ns=1))

    def test_load_hold_clear(self):
        self.register.set_data(0b101010, 0)
        self.assertEqual(self.register.clock(10), (0b101010, ()))
        self.register.set_data(0b000001, 20)
        self.assertEqual(self.register.clock(30, load=False), (0b101010, ()))
        self.assertEqual(self.register.clock(40, clear=True), (0, ()))
        self.assertEqual(self.register.value(), 0)

    def test_unknown_register_is_not_zero(self):
        self.assertIsNone(self.register.value())

    def test_width_is_enforced(self):
        with self.assertRaises(ValueError):
            self.register.set_data(64, 0)
        with self.assertRaises(ValueError):
            TimedRegister(0)


class RegisterCircuitTests(unittest.TestCase):
    def test_shape_and_resources(self):
        circuit = build_register_circuit(6)
        self.assertEqual(circuit.name, "register6-next")
        inputs = {f"d{i}" for i in range(6)}
        inputs.update(f"q{i}" for i in range(6))
        inputs.update({"load", "clear"})
        self.assertEqual(set(circuit.inputs), inputs)
        self.assertEqual(set(circuit.outputs), {f"next{i}" for i in range(6)})
        resources = circuit.resources()
        self.assertEqual(resources["nand_gates"], 32)
        self.assertEqual(resources["quad_nand_packages"], 8)
        self.assertEqual(resources["unused_nand_sections"], 0)
        self.assertEqual(resources["max_logic_depth"], 5)

    def test_all_load_clear_combinations(self):
        circuit = build_register_circuit(3)
        for load in (0, 1):
            for clear in (0, 1):
                for data in range(8):
                    for held in range(8):
                        inputs = {f"d{i}": (data >> i) & 1 for i in range(3)}
                        inputs.update({f"q{i}": (held >> i) & 1 for i in range(3)})
                        inputs["load"] = load
                        inputs["clear"] = clear
                        outputs = circuit.evaluate(inputs)
                        for index in range(3):
                            if clear:
                                expected = 0
                            elif load:
                                expected = (data >> index) & 1
                            else:
                                expected = (held >> index) & 1
                            with self.subTest(load=load, clear=clear, data=data,
                                              held=held, bit=index):
                                self.assertIs(outputs[f"next{index}"],
                                              Logic.ONE if expected else Logic.ZERO)

    def test_clear_beats_load(self):
        circuit = build_register_circuit(2)
        outputs = circuit.evaluate({
            "d0": 1, "d1": 1, "load": 1, "clear": 1, "q0": 0, "q1": 0,
        })
        self.assertIs(outputs["next0"], Logic.ZERO)
        self.assertIs(outputs["next1"], Logic.ZERO)

    def test_hold_feedback_and_four_state(self):
        circuit = build_register_circuit(1)
        held = circuit.evaluate({"d0": 1, "load": 0, "clear": 0, "q0": 0})
        self.assertIs(held["next0"], Logic.ZERO)
        unknown = circuit.evaluate({"d0": 1, "load": 0, "clear": 0, "q0": Logic.X})
        self.assertIs(unknown["next0"], Logic.X)
        cleared = circuit.evaluate({"d0": 1, "load": 0, "clear": 1, "q0": Logic.X})
        self.assertIs(cleared["next0"], Logic.ZERO)
        unknown_data = circuit.evaluate({"d0": Logic.X, "load": 1, "clear": 0, "q0": 0})
        self.assertIs(unknown_data["next0"], Logic.X)

    def test_width_validation_and_single_bit_boundary(self):
        circuit = build_register_circuit(1)
        self.assertEqual(set(circuit.inputs), {"d0", "q0", "load", "clear"})
        self.assertEqual(set(circuit.outputs), {"next0"})
        for bad in (0, -1, 2.5, True, "6"):
            with self.assertRaises(ValueError):
                build_register_circuit(bad)


class GateRegisterTests(unittest.TestCase):
    def test_initial_state_is_unknown(self):
        register = GateRegister(3)
        self.assertIsNone(register.value())
        self.assertEqual(register.clock(0, 0, load=False), (None, ()))

    def test_load_hold_clear_and_priority(self):
        register = GateRegister(4)
        self.assertEqual(register.clock(0, 0b1010), (0b1010, ()))
        self.assertEqual(register.clock(1, 0b0101, load=False), (0b1010, ()))
        self.assertEqual(register.clock(2, 0b1111, load=True, clear=True), (0, ()))
        self.assertEqual(register.clock(3, 0b0011, load=True), (0b0011, ()))

    def test_none_data_is_an_unknown_bus(self):
        register = GateRegister(3)
        self.assertEqual(register.clock(0, None, load=True), (None, ()))
        self.assertEqual(register.clock(1, 0, load=False), (None, ()))
        self.assertEqual(register.clock(2, 0b110, load=True), (0b110, ()))
        self.assertEqual(register.clock(3, None, load=True), (None, ()))

    def test_cells_are_the_only_storage(self):
        register = GateRegister(2)
        self.assertIs(register.cells, register.register.cells)
        register.clock(0, 0b10)
        self.assertEqual(register.value(), 0b10)
        self.assertEqual(register.register.value(), 0b10)
        register.clear(1)
        self.assertEqual(register.value(), 0)

    def test_no_invented_timing(self):
        register = GateRegister(2)
        for cell in register.cells:
            self.assertIsNone(cell.timing.setup_ns)
            self.assertIsNone(cell.timing.hold_ns)
            self.assertIs(cell.q, Logic.X)
        self.assertEqual(register.clock(0, 1), (1, ()))

    def test_matches_timed_register_for_given_timing(self):
        timing = DffTiming(setup_ns=2, hold_ns=1)
        gates = GateRegister(4, timing)
        cells = TimedRegister(4, timing)
        gates.register.set_data(0b0101, 0)
        cells.set_data(0b0101, 0)
        self.assertEqual(gates.clock(10, 0b0101), cells.clock(10, load=True))
        self.assertEqual(gates.clock(20, 0b1010, load=False), cells.clock(20, load=False))
        gates.register.set_data(0b1010, 30)
        cells.set_data(0b1010, 30)
        self.assertEqual(gates.clock(40, 0b1010), cells.clock(40, load=True))
        gate_clear = gates.clock(50, 0, clear=True)
        timed_clear = cells.clock(50, clear=True)
        self.assertEqual(gate_clear[0], timed_clear[0])
        self.assertEqual(gate_clear[0], 0)

    def test_setup_violation_is_passed_through_not_invented(self):
        timing = DffTiming(setup_ns=2, hold_ns=1)
        gates = GateRegister(1, timing)
        cells = TimedRegister(1, timing)
        gates.register.set_data(1, 10)
        cells.set_data(1, 10)
        actual = gates.clock(11, 1, load=True)
        expected = cells.clock(11, load=True)
        self.assertEqual(actual, expected)
        self.assertEqual(actual, (None, ("setup",)))

    def test_resources_and_verify(self):
        register = GateRegister(4)
        resources = register.resources()
        self.assertEqual(resources["nand_gates"], 22)
        self.assertEqual(resources["quad_nand_packages"], 6)
        self.assertEqual(register.packages, 6)
        report = register.verify()
        self.assertTrue(report["verified"])
        self.assertEqual(report["width"], 4)
        self.assertEqual(report["nand_gates"], 22)
        self.assertEqual(report["max_logic_depth"], 5)
        self.assertGreater(report["combinational_vectors"], 0)
        self.assertGreater(report["four_state_vectors"], 0)

    def test_default_width_and_verify(self):
        register = GateRegister()
        self.assertEqual(register.width, 6)
        report = register.verify()
        self.assertEqual(report["nand_gates"], 32)
        self.assertEqual(report["quad_nand_packages"], 8)
        self.assertEqual(report["max_logic_depth"], 5)
        self.assertTrue(report["clear_beats_load"])
        self.assertTrue(report["hold_via_q_feedback"])
        self.assertTrue(report["timing_cross_checked"])

    def test_width_and_time_validation(self):
        with self.assertRaises(ValueError):
            GateRegister(0)
        register = GateRegister(2)
        with self.assertRaises(ValueError):
            register.clock(-1, 0)
        with self.assertRaises(ValueError):
            register.clock(0, 4)
        self.assertEqual(register.clock(1, 3), (3, ()))


class BakTests(unittest.TestCase):
    def test_buffer_ring_and_capacity(self):
        bak = ArithmeticCommandBuffer()
        for value in (1, 2, 3, 4):
            self.assertTrue(bak.try_receive(value))
        self.assertFalse(bak.try_receive(5))
        self.assertEqual(bak.peek(), 1)
        self.assertEqual(bak.accept_operand(True, True), 1)
        self.assertEqual(bak.accept_operand(True, True), 2)
        self.assertEqual(bak.count, 2)
        self.assertEqual(bak.accept_operand(False, True), None)
        self.assertEqual(bak.accept_operand(True, False), None)
        self.assertEqual(bak.accept_operand(True, True), 3)
        self.assertEqual(bak.accept_operand(True, True), 4)
        self.assertTrue(bak.try_receive(5))
        self.assertEqual(bak.count, 1)
        self.assertEqual(bak.accept_operand(True, True), 5)
        self.assertEqual(bak.count, 0)
        bak.clear()
        self.assertEqual(bak.count, 0)

    def test_command_width_is_checked(self):
        bak = ArithmeticCommandBuffer()
        with self.assertRaises(ValueError):
            bak.try_receive(1 << 17)

    def test_pvr_and_spop_are_separate(self):
        pipeline = ArithmeticPipeline()
        pipeline.commands.try_receive(0x10001)
        self.assertFalse(pipeline.try_accept_operand(True))
        pipeline.grant_permission()
        self.assertFalse(pipeline.try_accept_operand(False))
        self.assertTrue(pipeline.try_accept_operand(True))
        self.assertEqual(pipeline.commands.count, 0)
        self.assertEqual(pipeline.prepared, 0x10001)
        # A prepared operation can start because no predecessor is active.
        self.assertTrue(pipeline.try_start())
        self.assertEqual(pipeline.active, 0x10001)
        self.assertFalse(pipeline.try_start())
        self.assertEqual(pipeline.complete(), 0x10001)
        self.assertIsNone(pipeline.active)

    def test_izop_without_active_is_an_error(self):
        with self.assertRaises(RuntimeError):
            ArithmeticPipeline().complete()


if __name__ == "__main__":
    unittest.main()
