"""Standalone gate-level address bridge: structure, independent oracle, trace.

The bridge owns RP/RZ/EA/phys/prot in DFF records only.  The NAND mapper and
the Python `PageMap` oracle are checked against each other on each step; no C#
runner and no second logic executor is involved.  This is a reusable slice,
not an integrated CPU path and not an electrically verified design.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import gate_address_bridge as AB  # noqa: E402
import cpu_internal_netlist as CIN  # noqa: E402
from memory_block import PAGES, PAGE_BITS, PAGE_WORDS, PageMap  # noqa: E402
from netlist import Logic  # noqa: E402

TRACE_SHA256 = (
    "bd6f1785fc0de5879dd62824966cdddf2b58712ebc3b26558351dec797620f7c"
)


class GateAddressBridgeTests(unittest.TestCase):
    steps = 24
    trace_steps = 20
    rp_end = PAGES * PAGE_BITS
    rz_end = rp_end + PAGES
    ea_end = rz_end + 15
    phys_end = ea_end + 15

    @staticmethod
    def _level_int(level):
        if level == Logic.ONE:
            return 1
        if level == Logic.ZERO:
            return 0
        raise AssertionError(f"Unexpected logic level: {level!r}")

    @staticmethod
    def _bits_int(levels, count, offset=0):
        result = 0
        for bit, level in enumerate(levels[offset:offset + count]):
            if level == Logic.ONE:
                result |= 1 << bit
            elif level != Logic.ZERO:
                raise AssertionError(f"Unexpected level at {offset + bit}: {level!r}")
        return result

    def test_bridge_structure_is_explicit(self):
        spec = AB.build_address_bridge_slice()
        self.assertEqual(spec.kind, "address_bridge")
        self.assertEqual(spec.width, 223)
        self.assertEqual(len(spec.dff), 223)
        self.assertEqual([name for name, _ in spec.circuits], ["mapping", "io"])
        self.assertGreater(len(spec.circuits[0][1].gates), 0)
        # io is a pure pass-through: its outputs alias input wires, no gates.
        self.assertEqual(spec.circuits[1][1].gates, [])

        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 207, "mid": 0, "post": 223})

        self.assertEqual(spec.external_inputs, tuple(
            [f"io.ea{bit}" for bit in range(15)]
            + [f"io.rz{page}" for page in range(PAGES)]
            + ["io.clear", "io.load_ea", "io.load_rz"]
        ))
        self.assertEqual(len(spec.external_inputs), 50)

        names = [record["name"] for record in spec.dff]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names[:2], ["rp0b0", "rp0b1"])
        self.assertEqual(names[self.rp_end], "rz0")
        self.assertEqual(names[self.rz_end], "ea0")
        self.assertEqual(names[self.ea_end], "phys0")
        self.assertEqual(names[-1], "prot")

        for page in range(PAGES):
            for bit in range(PAGE_BITS):
                record = spec.dff[page * PAGE_BITS + bit]
                self.assertEqual(
                    record["initial"], (CIN.MEMORY_INITIAL_PAGES[page] >> bit) & 1)
        for record in spec.dff[self.rp_end:]:
            self.assertEqual(record["initial"], 0)
        for record in spec.dff[:self.rp_end]:
            self.assertEqual(record["load"], "io.$zero")
        for record in spec.dff[self.rp_end:self.rz_end]:
            self.assertEqual(record["load"], "io.load_rz")
        for record in spec.dff[self.rz_end:self.ea_end]:
            self.assertEqual(record["load"], "io.load_ea")
        for record in spec.dff[self.ea_end:]:
            self.assertEqual(record["load"], "io.$one")
        self.assertTrue(all(record["hold"] == "io.$zero" for record in spec.dff))
        self.assertTrue(all(record["clear"] == "io.clear" for record in spec.dff))

        # Exporter-style driver check: circuit inputs and DFF D wires accept one
        # link each; gate outputs, constants and Q wires are never link targets.
        d_wires = {record["d"] for record in spec.dff}
        input_ports = {
            f"{name}.{port}" for name, circuit in spec.circuits
            for port in circuit.inputs
        }
        targets = [target for _, _, target in spec.links]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertTrue(set(targets) <= d_wires | input_ports)
        for record in spec.dff:
            self.assertIn(record["d"], targets)
        for name, circuit in spec.circuits:
            input_wires = set(circuit.inputs.values())
            for port, wire in circuit.outputs.items():
                endpoint = f"{name}.{port}"
                if endpoint in targets:
                    self.assertIn(
                        wire, input_wires,
                        f"gate output used as link target: {endpoint}",
                    )

    def test_bridge_matches_page_map_and_nand_observations(self):
        spec = AB.build_address_bridge_slice()
        state = AB.address_bridge_initial_state(spec)
        oracle = PageMap()
        oracle.pages = list(CIN.MEMORY_INITIAL_PAGES)
        oracle.protection = 0

        for step in range(self.steps):
            inputs = AB.address_bridge_inputs(step)
            address = self._bits_int(
                [inputs[f"io.ea{bit}"] for bit in range(15)], 15)
            new_rz = sum(1 << page for page in range(PAGES)
                         if inputs[f"io.rz{page}"] == Logic.ONE)
            old_pages = [
                self._bits_int(state, PAGE_BITS, page * PAGE_BITS)
                for page in range(PAGES)
            ]
            old_rz = self._bits_int(state, PAGES, self.rp_end)

            # The mapping NAND network reads the previous RP/RZ state.
            oracle.pages = old_pages
            oracle.protection = old_rz
            page = address // PAGE_WORDS
            physical = oracle.translate(address)
            self.assertEqual(oracle.evaluate_translate(address), physical,
                             f"step {step}: NAND translate")
            protected = oracle.is_protected(page)
            self.assertEqual(oracle.evaluate_protected(address), protected,
                             f"step {step}: NAND protection")

            expected = []
            for mapped in old_pages:
                expected.extend((mapped >> bit) & 1 for bit in range(PAGE_BITS))
            expected.extend((new_rz >> page) & 1 for page in range(PAGES))
            expected.extend((address >> bit) & 1 for bit in range(15))
            expected.extend((physical >> bit) & 1 for bit in range(15))
            expected.append(int(protected))
            self.assertEqual(len(expected), 223)

            state = AB.address_bridge_reference(spec, inputs, state)
            for record, level, wanted in zip(spec.dff, state, expected):
                self.assertEqual(
                    self._level_int(level), wanted,
                    f"step {step} {record['name']}",
                )

    def test_clear_precedes_load_and_hold(self):
        spec = AB.build_address_bridge_slice()
        state = AB.address_bridge_initial_state(spec)
        for step in range(3):
            state = AB.address_bridge_reference(
                spec, AB.address_bridge_inputs(step), state)
        self.assertTrue(any(level == Logic.ONE for level in state))

        for load_ea, load_rz in ((Logic.ONE, Logic.ONE),
                                 (Logic.ZERO, Logic.ZERO)):
            inputs = dict(AB.address_bridge_inputs(3))
            inputs["io.clear"] = Logic.ONE
            inputs["io.load_ea"] = load_ea
            inputs["io.load_rz"] = load_rz
            cleared = AB.address_bridge_reference(spec, inputs, state)
            self.assertEqual(cleared, (Logic.ZERO,) * 223)

        # Without clear, low loads hold EA/RZ while phys/prot still observe the
        # mapper; RP stays held either way.
        inputs = dict(AB.address_bridge_inputs(3))
        inputs["io.load_ea"] = Logic.ZERO
        inputs["io.load_rz"] = Logic.ZERO
        held = AB.address_bridge_reference(spec, inputs, state)
        self.assertEqual(held[:self.rp_end], state[:self.rp_end])
        self.assertEqual(held[self.rp_end:self.rz_end],
                         state[self.rp_end:self.rz_end])
        self.assertEqual(held[self.rz_end:self.ea_end],
                         state[self.rz_end:self.ea_end])
        self.assertNotEqual(held[self.ea_end:self.phys_end],
                            state[self.ea_end:self.phys_end])

    def test_python_state_trace_hash(self):
        spec = AB.build_address_bridge_slice()
        state = AB.address_bridge_initial_state(spec)
        trace = []
        for step in range(self.trace_steps):
            state = AB.address_bridge_reference(
                spec, AB.address_bridge_inputs(step), state)
            trace.append(CIN.state_hash(state))

        digest = trace[-1]
        print(f"address_bridge_trace_sha256={digest}")
        self.assertEqual(len(trace), self.trace_steps)
        self.assertTrue(all(len(value) == 64 for value in trace))
        self.assertEqual(digest, TRACE_SHA256)


if __name__ == "__main__":
    unittest.main()
