"""Standalone gate microsequencer: structure, oracle, priority and trace.

The 71 DFF records are the only storage.  ``MicrocodeBlock``, ``ControlStore``,
``MicrocodeRom`` and ``decoder`` are read-only oracles; the slice itself is a
NAND graph evaluated exclusively through ``_evaluate_linked``.  This is not an
integrated CPU slice, not an electrical design and not guest execution.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
import gate_microsequence as GM  # noqa: E402
from control_store import ControlStore, STAGE_NAMES, STAGE_STROBES  # noqa: E402
from decoder import all_opcodes, kind_of  # noqa: E402
from microcode_block import (  # noqa: E402
    CONTROL_NAMES, KINDS, MicrocodeBlock, MicrocodeRom,
    decode_control_word, encode_control_word,
)
from netlist import Logic, bus_value  # noqa: E402

TRACE_SHA256 = (
    "f921373126f991e9565d72dd6e0b7efed41cf17357cf0736a13eecaae140e49e"
)

STAGE_OFFSET = 0
OPCODE_OFFSET = STAGE_OFFSET + 2          # 2
KIND_OFFSET = OPCODE_OFFSET + 7           # 9
STROBE_OFFSET = KIND_OFFSET + 3           # 12
FLAG_OFFSET = STROBE_OFFSET + 7           # 19
UCOMMAND_OFFSET = FLAG_OFFSET + 4         # 23
STROBE_MASK = ((1 << 7) - 1) << STROBE_OFFSET
WORD_STROBE_MASK = ((1 << 7) - 1) << 2  # CONTROL_SHIFT of the shared codec


class GateMicrosequenceTests(unittest.TestCase):
    oracle_steps = tuple(range(24)) + (80, 81, 82, 83)
    trace_steps = 20

    @staticmethod
    def _bits(q, offset, width):
        value = 0
        for index in range(width):
            level = q[offset + index]
            if level == Logic.ONE:
                value |= 1 << index
            elif level != Logic.ZERO:
                raise AssertionError(f"Unexpected level {level!r} at {offset + index}")
        return value

    @staticmethod
    def _strobe_value(strobes):
        return sum(1 << CONTROL_NAMES.index(name) for name in strobes)

    def test_slice_structure_is_explicit(self):
        spec = GM.build_microsequence_slice()
        self.assertEqual(GM.SLICE_KIND, "microsequence")
        self.assertEqual(spec.kind, GM.SLICE_KIND)
        self.assertEqual(GM.SLICE_WIDTH, 71)
        self.assertEqual(spec.width, GM.SLICE_WIDTH)
        self.assertEqual(len(spec.dff), 71)
        self.assertEqual([name for name, _ in spec.circuits],
                         ["issue", "microfront", "io"])

        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 14, "mid": 13, "post": 71})

        circuits = spec.circuit_map()
        self.assertGreater(len(circuits["issue"].gates), 0)
        self.assertGreater(len(circuits["microfront"].gates), 0)
        # io is a real-port pass-through: no gates and no state.
        self.assertEqual(circuits["io"].gates, [])

        expected_external = (
            [f"io.opcode{index}" for index in range(7)]
            + ["io.valid", "io.operand_ready", "io.fault",
               "io.completion_held", "io.general_clear", "io.clear"]
        )
        self.assertEqual(list(spec.external_inputs), list(expected_external))
        self.assertEqual(set(GM.microsequence_inputs(0)),
                         set(spec.external_inputs))
        self.assertTrue(all(name.startswith("io.")
                            for name in spec.external_inputs))

        names = [record["name"] for record in spec.dff]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names[:2], ["stage0", "stage1"])
        self.assertEqual(names[2:9], [f"op{i}" for i in range(7)])
        self.assertEqual(names[9:12], [f"kind{i}" for i in range(3)])
        self.assertEqual(names[12:19], list(CONTROL_NAMES))
        self.assertEqual(names[19:23], list(GM.FLAG_NAMES))
        self.assertEqual(names[23:], [f"ucmd{i}" for i in range(48)])
        for record in spec.dff:
            self.assertEqual(record["q"], record["name"])
            self.assertEqual(record["hold"], "io.$zero")
            self.assertEqual(record["clear"], "io.clear")
            self.assertEqual(record["initial"], 0)
        for record in spec.dff[2:12]:
            self.assertEqual(record["load"], "io.valid")

        # Exporter-style resolve check: only circuit inputs and DFF D wires can
        # be link targets, and each D wire has exactly one driver.
        input_ports = {
            f"{name}.{port}" for name, circuit in spec.circuits
            for port in circuit.inputs
        }
        d_wires = {record["d"] for record in spec.dff}
        q_wires = {record["q"] for record in spec.dff}
        targets = [target for _, _, target in spec.links]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertTrue(set(targets) <= input_ports | d_wires)
        self.assertFalse(set(targets) & q_wires)
        for record in spec.dff:
            self.assertIn(record["d"], targets)
            self.assertIn(record["d"], d_wires)
        for kind, source, target in spec.links:
            self.assertIn(kind, ("pre", "mid", "post"))
            self.assertTrue(source in input_ports | d_wires | q_wires
                            or any(source == f"{name}.{port}"
                                   for name, circuit in spec.circuits
                                   for port in circuit.outputs)
                            or source.endswith((".$zero", ".$one")))

        self.assertTrue(GM.ASSUMPTIONS)
        self.assertTrue(GM.UNMODELLED)
        self.assertTrue(any("UCOMMAND" in text for text in GM.ASSUMPTIONS))
        self.assertTrue(any("microprogram" in text for text in GM.UNMODELLED))

    def test_microfront_truth_table_matches_microcode_block(self):
        """All stage/control vectors keep the NAND next-stage priority."""
        spec = GM.build_microsequence_slice()
        microfront = spec.circuit_map()["microfront"]
        block = MicrocodeBlock()
        checked = 0
        for stage in range(4):
            for in_range in (0, 1):
                for kind_valid in (0, 1):
                    for operand_ready in (0, 1):
                        for fault in (0, 1):
                            for completion_held in (0, 1):
                                for general_clear in (0, 1):
                                    prepared = int(stage == 1)
                                    active = int(stage == 2)
                                    complete = int(stage == 3)
                                    queued = in_range & kind_valid
                                    expected = block.circuit.evaluate({
                                        "prepared": prepared,
                                        "active": active,
                                        "complete": complete,
                                        "queued": queued,
                                        "operand_ready": operand_ready,
                                        "fault": fault,
                                        "completion_held": completion_held,
                                        "general_clear": general_clear,
                                    })
                                    inputs = {
                                        "stage0": stage & 1,
                                        "stage1": (stage >> 1) & 1,
                                        "in_range": in_range,
                                        "kind_valid": kind_valid,
                                        "unsupported": 1 - in_range,
                                        "kind0": 0, "kind1": 0, "kind2": 0,
                                        "op0": 0, "op1": 0, "op2": 0,
                                        "op3": 0, "op4": 0, "op5": 0,
                                        "op6": 0,
                                        "valid": 1,
                                        "operand_ready": operand_ready,
                                        "fault": fault,
                                        "completion_held": completion_held,
                                        "general_clear": general_clear,
                                    }
                                    actual = microfront.evaluate(inputs)
                                    for bit in range(2):
                                        self.assertEqual(
                                            actual[f"stage{bit}"],
                                            expected[f"stage{bit}"],
                                            f"stage{bit} stage={stage}",
                                        )
                                        self.assertEqual(
                                            actual[f"next{bit}"],
                                            expected[f"next{bit}"],
                                            f"next{bit} stage={stage} "
                                            f"clear={general_clear}",
                                        )
                                    for name in CONTROL_NAMES:
                                        self.assertEqual(
                                            actual[name], expected[name],
                                            f"{name} stage={stage} "
                                            f"clear={general_clear}",
                                        )
                                    checked += 1
        self.assertEqual(checked, 4 * 2 * 2 * 2 * 2 * 2 * 2)

    def test_oracle_over_24_plus_unsupported_steps(self):
        spec = GM.build_microsequence_slice()
        block = MicrocodeBlock()
        store = ControlStore()
        rom = MicrocodeRom()
        names = all_opcodes()
        q = None
        for step in self.oracle_steps:
            inputs = GM.microsequence_inputs(step)
            opcode = step & 0x7F
            supported = opcode < 80
            operand_ready = inputs["io.operand_ready"] == Logic.ONE
            fault = inputs["io.fault"] == Logic.ONE
            completion_held = inputs["io.completion_held"] == Logic.ONE
            general_clear = inputs["io.general_clear"] == Logic.ONE

            if supported:
                name = names[opcode]
                kind_name = kind_of(name)
                kind_index = KINDS.index(kind_name)
                stage = self._bits(q, STAGE_OFFSET, 2) if q is not None else 0
                prepared, active, complete = (int(stage == 1), int(stage == 2),
                                              int(stage == 3))
                probed = block.circuit.evaluate({
                    "prepared": prepared,
                    "active": active,
                    "complete": complete,
                    # valid=1, in_range=1 and kind_valid=1 for all 80 opcodes.
                    "queued": 1,
                    "operand_ready": int(operand_ready),
                    "fault": int(fault),
                    "completion_held": int(completion_held),
                    "general_clear": int(general_clear),
                })
                strobes = frozenset(name for name in CONTROL_NAMES
                                    if probed[name] == Logic.ONE)
                # The NAND stage output is forced to IDLE by general clear;
                # the control store row is still addressed by the old stage.
                stage_out = bus_value(probed, "stage", 2)
                next_stage = bus_value(probed, "next", 2)
                entry = store.lookup(opcode, stage)
                self.assertEqual(entry.opcode, name)
                self.assertEqual(entry.kind, kind_name)
                self.assertEqual(entry.strobes,
                                 frozenset((STAGE_STROBES[stage],)))
                self.assertEqual(rom.select(stage, kind_name).strobe,
                                 STAGE_STROBES[stage])
                # entry.next_stage is the canonical transition; actual next may
                # hold or clear, so only the canonical word is compared here.
                canonical = encode_control_word(
                    stage, entry.next_stage, entry.strobes, opcode)
                self.assertEqual(entry.word, canonical)
                self.assertEqual(STAGE_NAMES[stage], entry.stage_name)
            else:
                kind_index = KINDS.index("unknown")
                strobes = frozenset()
                next_stage = None

            q = GM.microsequence_reference(spec, inputs, q)
            self.assertEqual(len(q), 71)
            self.assertEqual(self._bits(q, OPCODE_OFFSET, 7), opcode,
                             f"step {step} opcode")
            self.assertEqual(self._bits(q, KIND_OFFSET, 3), kind_index,
                             f"step {step} kind")
            word = self._bits(q, UCOMMAND_OFFSET, 48)
            flags = self._bits(q, FLAG_OFFSET, 4)

            if supported:
                self.assertEqual(self._bits(q, STAGE_OFFSET, 2), next_stage,
                                 f"step {step} stage")
                raw_strobes = frozenset(
                    CONTROL_NAMES[index]
                    for index in range(len(CONTROL_NAMES))
                    if self._bits(q, STROBE_OFFSET + index, 1)
                )
                self.assertEqual(raw_strobes, strobes, f"step {step} strobes")
                expected_word = encode_control_word(
                    stage_out, next_stage, strobes, opcode)
                self.assertEqual(word, expected_word, f"step {step} UCOMMAND")
                decoded = decode_control_word(word)
                self.assertEqual(decoded["stage"], stage_out)
                self.assertEqual(decoded["next_stage"], next_stage)
                self.assertEqual(decoded["strobes"], strobes)
                self.assertEqual(decoded["opcode_index"], opcode)
                self.assertEqual(decoded["reserved"], 0)
                self.assertEqual(word & WORD_STROBE_MASK,
                                 self._strobe_value(strobes) << 2)
                # valid / ready / busy / unsupported
                self.assertEqual(flags & 1, 1)
                self.assertEqual((flags >> 1) & 1, int(operand_ready))
                # busy observes the stage that was latched before this edge.
                self.assertEqual((flags >> 2) & 1, int(stage != 0))
                self.assertEqual((flags >> 3) & 1, 0)
            else:
                # Explicit verdict: no silent zero issue.
                self.assertEqual(flags & 1, 0)
                self.assertEqual(flags & 8, 8, f"step {step} unsupported")
                self.assertEqual(word & WORD_STROBE_MASK, 0,
                                 f"step {step} gated strobes")
                decoded = decode_control_word(word)
                self.assertEqual(decoded["opcode_index"], opcode)
                self.assertEqual(decoded["strobes"], frozenset())
                self.assertEqual(decoded["reserved"], 0)

    def test_clear_priority_over_load_hold_and_strobes(self):
        spec = GM.build_microsequence_slice()
        q = None
        for step in range(4):
            q = GM.microsequence_reference(spec, GM.microsequence_inputs(step), q)
        self.assertTrue(any(level == Logic.ONE for level in q))

        # DFF capture: clear beats load and hold even with all data ones.
        self.assertEqual(
            CIN._capture_next(Logic.ONE, Logic.ONE, Logic.ONE,
                              Logic.ONE, Logic.ZERO),
            Logic.ZERO,
        )
        inputs = {name: Logic.ONE for name in spec.external_inputs}
        cleared = GM.microsequence_reference(spec, inputs, q)
        self.assertEqual(cleared, (Logic.ZERO,) * 71)

        held_spec = replace(spec, dff=tuple(
            dict(record, hold="io.$one") for record in spec.dff))
        self.assertEqual(
            GM.microsequence_reference(held_spec, inputs, q),
            (Logic.ZERO,) * 71,
        )

        # Next-stage priority: general clear wins over retire/hold, and no
        # strobe other than hold/clear survives.  q after step 3 is COMPLETE.
        self.assertEqual(self._bits(q, STAGE_OFFSET, 2), 3)
        inputs = dict(GM.microsequence_inputs(4))
        inputs["io.general_clear"] = Logic.ONE
        inputs["io.fault"] = Logic.ONE
        inputs["io.completion_held"] = Logic.ONE
        inputs["io.valid"] = Logic.ONE
        inputs["io.operand_ready"] = Logic.ONE
        after_clear = GM.microsequence_reference(spec, inputs, q)
        self.assertEqual(self._bits(after_clear, STAGE_OFFSET, 2), 0)
        raw = self._bits(after_clear, STROBE_OFFSET, 7)
        self.assertEqual(raw, (1 << CONTROL_NAMES.index("hold"))
                         | (1 << CONTROL_NAMES.index("clear")))
        self.assertEqual(self._bits(after_clear, UCOMMAND_OFFSET, 48)
                         & WORD_STROBE_MASK,
                         ((1 << CONTROL_NAMES.index("hold"))
                          | (1 << CONTROL_NAMES.index("clear"))) << 2)

    def test_twenty_step_trace_hash_is_reproducible(self):
        spec = GM.build_microsequence_slice()
        state = None
        hashes = []
        for step in range(self.trace_steps):
            state = GM.microsequence_reference(
                spec, GM.microsequence_inputs(step), state)
            hashes.append(CIN.state_hash(state))
        self.assertEqual(len(hashes), self.trace_steps)
        self.assertTrue(all(len(value) == 64 for value in hashes))
        self.assertEqual(hashes[-1], TRACE_SHA256)

        repeated = None
        for step in range(self.trace_steps):
            repeated = GM.microsequence_reference(
                spec, GM.microsequence_inputs(step), repeated)
        self.assertEqual(CIN.state_hash(repeated), TRACE_SHA256)
        print(f"\nmicrosequence 20-step state hash: {TRACE_SHA256}")


if __name__ == "__main__":
    unittest.main()
