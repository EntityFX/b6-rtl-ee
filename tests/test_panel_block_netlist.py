"""Targeted tests for the explicit logical panel NAND network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from netlist import Circuit, Logic  # noqa: E402
from panel_block import (  # noqa: E402
    CONTROLS, PANEL_REGISTER_ORDER, PanelBlock, PanelCommand,
)
from panel_block_netlist import (  # noqa: E402
    ERROR_CODES, MAX_DEBOUNCE, SCHEMA, PanelBlockNetlist,
    UnsupportedSequence, build_circuit, make_inputs, probe, probe_step,
    resources, snapshot,
)


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsInstance(first, Circuit)
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["contact0"], second.inputs["contact0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = {gate.y.index for gate in first.gates}
        self.assertEqual(len(outputs), len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(g["type"] == "NAND2" for g in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertEqual(exported, build_circuit().export())

    def test_resources_match_a_fresh_circuit(self):
        net = PanelBlockNetlist()
        raw = build_circuit().resources()
        resources = net.resources()
        for key in ("nand_gates", "packages", "quad_nand_packages", "depth",
                    "max_logic_depth", "unused_nand_sections"):
            self.assertIn(key, resources)
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["nand_gates"], len(net.circuit.gates))
        self.assertEqual(resources["packages"], raw["quad_nand_packages"])
        self.assertEqual(resources["quad_nand_packages"],
                         raw["quad_nand_packages"])
        self.assertEqual(resources["depth"], raw["max_logic_depth"])
        self.assertEqual(resources["max_logic_depth"], raw["max_logic_depth"])
        self.assertEqual(resources["unused_nand_sections"],
                         raw["unused_nand_sections"])
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        self.assertEqual(resources["packages"],
                         (resources["nand_gates"] + 3) // 4)
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])

    def test_module_resources_match_a_fresh_circuit(self):
        fresh = build_circuit().resources()
        got = resources()
        for key in ("nand_gates", "quad_nand_packages",
                    "unused_nand_sections", "max_logic_depth"):
            self.assertEqual(got[key], fresh[key], key)
        self.assertEqual(got["packages"], got["quad_nand_packages"])
        self.assertEqual(got["depth"], got["max_logic_depth"])
        self.assertEqual(got["part"], "K155LA3")
        self.assertEqual(got["sections_per_package"], 4)

    def test_x_and_z_propagate_instead_of_becoming_zero(self):
        net = PanelBlockNetlist()
        snap = snapshot(PanelBlock())
        pending_panel = PanelBlock(debounce_ticks=2)
        pending_panel.press("START")
        pending_panel.tick()  # one scan held: the next scan can commit
        debounced = snapshot(pending_panel)
        inputs = make_inputs(debounced, {"op": "tick"})
        inputs["contact0"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["contact_next0"], Logic.X)
        self.assertIs(raw["command0"], Logic.X)
        with self.assertRaises(ValueError):
            probe(inputs)

        inputs = make_inputs(debounced, {"op": "tick"})
        inputs["stable0"] = "Z"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["command0"], Logic.X)
        with self.assertRaises(ValueError):
            probe(inputs)

        bad = dict(snap)
        controls = dict(snap["controls"])
        controls["START"] = dict(controls["START"], contact="X")
        bad["controls"] = controls
        with self.assertRaises(ValueError):
            make_inputs(bad, {"op": "tick"})
        with self.assertRaises(ValueError):
            make_inputs(dict(snap, debounce_ticks="Z"), {"op": "tick"})

    def test_undefined_and_unsupported_inputs_are_refused(self):
        snap = snapshot(PanelBlock())
        with self.assertRaises(UnsupportedSequence):
            make_inputs(snap, {"op": "bogus"})
        with self.assertRaises(UnsupportedSequence):
            make_inputs(snap, {"op": "tick", "scans": 2})
        with self.assertRaises(UnsupportedSequence):
            make_inputs(snap, {"op": "tick", "scans": -1})
        with self.assertRaises(TypeError):
            make_inputs(snap, 5)
        with self.assertRaises(TypeError):
            make_inputs(5, {"op": "tick"})
        net = PanelBlockNetlist(debounce_ticks=MAX_DEBOUNCE + 1)
        before = net.snapshot()
        with self.assertRaises(UnsupportedSequence):
            net.step({"op": "tick"})
        self.assertEqual(net.snapshot(), before)
        self.assertEqual(net.report()["mismatches"], [])


class LogicalPanelTests(unittest.TestCase):
    def test_button_edges_and_switch_positions(self):
        panel = PanelBlock()
        got = probe_step(snapshot(panel), {"op": "press", "control": "START"})
        self.assertEqual(got["contact_levels"][0], 1)
        self.assertEqual(got["control_levels"][0], 1)
        self.assertEqual(got["commit"][0], 1)
        self.assertEqual(got["commands"][0], 1)
        self.assertEqual(got["command_tick_delta"], 0)
        self.assertEqual(got["errors"], (0,) * len(ERROR_CODES))

        got = probe_step(snapshot(panel), {"op": "release", "control": "START"})
        self.assertEqual(got["commands"], (0, 0, 0, 0, 0))
        got = probe_step(snapshot(panel), {"op": "set_switch",
                                           "control": "STOP", "on": True})
        self.assertEqual(got["commands"][1], 1)
        self.assertEqual(got["control_levels"][1], 1)
        panel.set_switch("STOP", True)
        got = probe_step(snapshot(panel), {"op": "toggle", "control": "STOP"})
        self.assertEqual(got["commands"][1], 1)  # switch-off is also a request
        self.assertEqual(got["control_levels"][1], 0)

    def test_debounce_is_an_explicit_scan_count(self):
        panel = PanelBlock(debounce_ticks=2)
        got = probe_step(snapshot(panel), {"op": "press", "control": "RESET"})
        self.assertEqual(got["commit"], (0, 0, 0, 0, 0))
        panel.press("RESET")
        panel.tick()
        self.assertEqual(panel.controls_report()["RESET"]["pending_ticks"], 1)
        got = probe_step(snapshot(panel), {"op": "tick"})
        self.assertEqual(got["commit"][2], 1)
        self.assertEqual(got["commands"][2], 1)
        self.assertEqual(got["pending_ticks"][2], 0)
        panel.tick()
        got = probe_step(snapshot(panel), {"op": "tick"})
        self.assertEqual(got["commit"][2], 0)  # already stable; no re-commit
        panel2 = PanelBlock(debounce_ticks=2)
        panel2.press("STEP")
        panel2.tick()
        got = probe_step(snapshot(panel2), {"op": "tick"})
        self.assertEqual(got["commit"][3], 1)
        self.assertEqual(got["commands"][3], 1)
        self.assertEqual(got["command_tick_delta"], 1)
        self.assertEqual(got["pending_ticks"][3], 0)

        short = PanelBlock(debounce_ticks=3)
        short.press("STEP")
        short.tick(2)
        short.release("STEP")
        got = probe_step(snapshot(short), {"op": "tick"})
        self.assertEqual(got["commit"][3], 0)

    def test_reset_button_is_only_a_request(self):
        panel = PanelBlock()
        panel.write_register("K", 0o1234)
        panel.latch(["K"])
        got = probe_step(snapshot(panel), {"op": "press", "control": "RESET",
                                           "register": "K"})
        self.assertEqual(got["commands"][2], 1)
        self.assertEqual(got["write_accepted"], 0)
        self.assertEqual(got["display_latched"][0], 1)
        self.assertEqual(got["display_low"], 0o1234 & 0xFF)
        panel.press("RESET")
        self.assertEqual(panel.take_commands(),
                         (PanelCommand("RESET", "button", True, 0),))
        self.assertEqual(panel.read_register("K"), 0o1234)
        self.assertEqual(panel.read_display("K"), 0o1234)

    def test_register_address_data_and_error_bus(self):
        panel = PanelBlock()
        got = probe_step(snapshot(panel),
                         {"op": "write", "register": "K", "value": 0b101})
        self.assertEqual(got["address_valid"], 1)
        self.assertEqual(got["address_index"], 0)
        self.assertEqual(got["write_accepted"], 1)
        self.assertEqual(got["data_low"], 0b101)

        got = probe_step(snapshot(panel), {"op": "write", "register": "K",
                                           "value": 1 << 15})
        self.assertEqual(got["write_accepted"], 0)
        self.assertEqual(got["errors"][ERROR_CODES.index("value_range")], 1)
        got = probe_step(snapshot(panel), {"op": "write", "register": "H",
                                           "value": -1})
        self.assertEqual(got["errors"][ERROR_CODES.index("bad_value")], 1)
        got = probe_step(snapshot(panel), {"op": "write", "register": "M0",
                                           "value": 0})
        self.assertEqual(got["errors"][ERROR_CODES.index("read_only")], 1)
        got = probe_step(snapshot(panel), {"op": "read", "register": "R"})
        self.assertEqual(got["errors"][ERROR_CODES.index("unknown_register")], 1)
        got = probe_step(snapshot(panel), {"op": "toggle", "control": "START"})
        self.assertEqual(got["errors"][ERROR_CODES.index("control_kind")], 1)

    def test_lamp_rows_latch_and_clear(self):
        panel = PanelBlock()
        panel.write_register("K", 0b101)
        panel.write_register("A", 0x1234)
        got = probe_step(snapshot(panel), {"op": "latch", "names": ("K",)})
        self.assertEqual(got["display_latched"][0], 1)
        self.assertEqual(got["display_latched"][1], 0)
        self.assertEqual(got["display_low"], 0b101)
        self.assertEqual(got["data_low"], 0b101)

        panel.latch(["K"])
        got = probe_step(snapshot(panel), {"op": "clear", "names": ("K",)})
        self.assertEqual(got["display_latched"][0], 0)
        self.assertEqual(got["display_low"], 0)
        self.assertEqual(got["data_low"], 0)

        got = probe_step(snapshot(panel), {"op": "latch", "names": None})
        self.assertEqual(got["display_latched"], (1,) * len(PANEL_REGISTER_ORDER))
        got = probe_step(snapshot(panel), {"op": "reset_panel"})
        self.assertEqual(got["display_latched"], (0,) * len(PANEL_REGISTER_ORDER))
        self.assertEqual(got["tick_cleared"], 1)

    def test_simultaneous_controls_commit_in_one_scan(self):
        panel = PanelBlock(debounce_ticks=2)
        for spec in ({"op": "press", "control": "START"},
                     {"op": "press", "control": "RESET"},
                     {"op": "set_switch", "control": "STOP", "on": True}):
            op = spec["op"]
            if op == "press":
                panel.press(spec["control"])
            else:
                panel.set_switch(spec["control"], spec["on"])
        panel.tick()
        got = probe_step(snapshot(panel), {"op": "tick"})
        self.assertEqual(got["commit"], (1, 1, 1, 0, 0))
        self.assertEqual(got["commands"], (1, 1, 1, 0, 0))
        self.assertEqual(got["command_tick_delta"], 1)


class CanonicalComparisonTests(unittest.TestCase):
    def test_directed_and_boundary_match_without_touching_a_caller(self):
        caller = PanelBlock(debounce_ticks=3)
        caller.write_register("K", 0o777)
        caller.press("START")
        caller.tick(2)
        caller.latch(["K"])
        before, before_report = snapshot(caller), caller.report()

        net = PanelBlockNetlist()
        net.compare_directed()
        net.compare_boundary()
        self.assertEqual(snapshot(caller), before)
        self.assertEqual(caller.report(), before_report)
        report = net.report()
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["operations"].get("tick", 0), 0)
        self.assertGreater(report["operations"].get("write", 0), 0)
        self.assertIsInstance(net.canonical, PanelBlock)

    def test_simultaneous_reset_and_invalid_inputs_match(self):
        net = PanelBlockNetlist()
        net.compare_simultaneous()
        net.compare_reset()
        net.compare_invalid_inputs()
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 0)
        self.assertGreater(report["operations"].get("reset_panel", 0), 0)
        self.assertGreater(report["operations"].get("write", 0), 0)

    def test_pseudorandom_sequence_is_deterministic(self):
        first, second = PanelBlockNetlist(), PanelBlockNetlist()
        first.compare_pseudorandom(seed=6, steps=120)
        second.compare_pseudorandom(seed=6, steps=120)
        one, two = first.report(), second.report()
        for key in ("compared", "operations", "mismatches"):
            self.assertEqual(one[key], two[key], key)
        self.assertGreater(one["compared"], 0)
        self.assertEqual(one["mismatches"], [])

        third = PanelBlockNetlist()
        third.compare_pseudorandom(seed=6, steps=120)
        again = third.report()
        self.assertEqual(again["compared"], one["compared"])
        self.assertEqual(again["operations"], one["operations"])
        self.assertEqual(again["mismatches"], [])
        self.assertEqual(third.snapshot()["tick"], first.snapshot()["tick"])

    def test_mismatch_is_recorded_not_silently_patched(self):
        net = PanelBlockNetlist()
        net.step({"op": "press", "control": "START"},
                 overrides={"commands": (0, 0, 0, 0, 0),
                            "command_tick_delta": 1})
        report = net.report()
        self.assertEqual(len(report["mismatches"]), 2)
        fields = {item["field"]: item for item in report["mismatches"]}
        self.assertEqual(fields["commands"]["expected"], (0, 0, 0, 0, 0))
        self.assertEqual(fields["commands"]["observed"], (1, 0, 0, 0, 0))
        self.assertEqual(fields["command_tick_delta"]["expected"], 1)
        self.assertEqual(fields["command_tick_delta"]["observed"], 0)
        self.assertEqual(net.snapshot()["controls"]["START"]["active"], True)
        self.assertEqual(len(net.snapshot()["commands"]), 1)

        net.reset_observations()
        net.step({"op": "press", "control": "START"})
        self.assertEqual(net.report()["mismatches"], [])
        self.assertEqual(net.snapshot()["controls"]["START"]["active"], True)

    def test_invalid_operand_is_refused_without_mutation(self):
        net = PanelBlockNetlist()
        before = net.snapshot()
        for spec in ({"op": "tick", "scans": 0},
                     {"op": "tick", "scans": 2},
                     {"op": "tick", "scans": True},
                     {"op": "bogus"}):
            with self.subTest(spec=spec):
                with self.assertRaises(UnsupportedSequence):
                    net.step(spec)
        with self.assertRaises(TypeError):
            net.step(5)
        self.assertEqual(net.snapshot(), before)
        self.assertEqual(net.report()["mismatches"], [])

    def test_report_schema_resources_export_and_scope(self):
        net = PanelBlockNetlist()
        net.step({"op": "tick"})
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(SCHEMA, "besm6-panel-block-netlist-v1")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["resources"], net.resources())
        self.assertEqual(report["compare_fields"], list(report["compare_fields"]))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "panel_block_report.json"
            self.assertEqual(net.export(path), path)
            written = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(written["schema"], SCHEMA)
            self.assertEqual(written["compared"], report["compared"])
            self.assertEqual(written["resources"], report["resources"])
            with self.assertRaises(FileExistsError):
                net.export(path)
        self.assertEqual(net.report(), report)

    def test_no_physical_claims_or_second_state_owner(self):
        net = PanelBlockNetlist()
        text = json.dumps(net.report())
        for token in ("MHz", "frequency_hz", "clock_period", "gate_equivalent_count"):
            self.assertNotIn(token, text)
        self.assertIn("physical switches", text)
        self.assertIn("nanoseconds", text)
        self.assertFalse(any(name.startswith(("ns", "freq", "pin"))
                             for name in net.circuit.inputs))
        self.assertFalse(any(name.startswith(("ns", "freq", "pin"))
                             for name in net.circuit.outputs))
        self.assertFalse(any(hasattr(net, name)
                             for name in ("registers", "_display", "commands",
                                          "_commands", "schedule")))
        self.assertEqual(net.report()["state_owner"],
                         "chips.panel_block.PanelBlock (private instance)")
        self.assertEqual(net.report()["network"]["debounce"],
                         "one-hot pending/threshold, commit at pending+1 >= threshold")

    def test_control_and_register_order_is_canonical(self):
        report = PanelBlockNetlist().report()
        self.assertEqual(report["max_debounce"], MAX_DEBOUNCE)
        self.assertEqual(report["value_width"], 48)
        self.assertEqual(len(CONTROLS), 5)
        self.assertEqual(PANEL_REGISTER_ORDER[:4], ("K", "H", "A", "Y"))
        self.assertIn("bad_names", report["error_codes"])
        self.assertIn("value_range", report["error_codes"])


if __name__ == "__main__":
    unittest.main()
