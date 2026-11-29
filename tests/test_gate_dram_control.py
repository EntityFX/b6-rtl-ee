"""Standalone gate-level DRAM control/arbitration slice tests.

The NAND slice under test is ``chips.gate_dram_control``.  Every step is checked
against a separate integer oracle that never calls ``_evaluate_linked``: the
oracle computes grants, strobes, decode fields, refresh increment and DFF
capture directly from the input bits and the previous observable state.

Scope: control/arbitration FSM only.  This is not a 32Kx50 DRAM array, not
electrical timing, not a pinout and not a verified DRAM controller.  The row /
column geometry, refresh > CPU > DMA priority and one-row-per-grant cadence are
explicit engineering assumptions in ``gate_dram_control.ASSUMPTIONS``.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
import gate_dram_control as DC  # noqa: E402
from memory_block import (  # noqa: E402
    MASK50, OFFSET_BITS, PAGES, PAGE_WORDS,
)
from netlist import Logic  # noqa: E402

TRACE_SHA256 = (
    "85b80fcf1cd5aa0604d76072cc0a2f83389c359fb5788c392fd9254ca99006ea"
)

A0 = 0
W0 = A0 + DC.ADDRESS_BITS
R0 = W0 + DC.DATA_BITS
FLAGS0 = R0 + DC.DATA_BITS
RAS, CAS, WE_LATCH = FLAGS0, FLAGS0 + 1, FLAGS0 + 2
ROW0 = FLAGS0 + 3
COL0 = ROW0 + DC.ROW_BITS
REFRESH0 = COL0 + DC.COL_BITS
ARB0 = REFRESH0 + DC.REFRESH_BITS
ACK, BUSY, CONFLICT, UNSUPPORTED = ARB0 + 3, ARB0 + 4, ARB0 + 5, ARB0 + 6


def _bit(inputs, name):
    level = inputs[name]
    if level not in (Logic.ZERO, Logic.ONE):
        raise AssertionError(f"{name} is not binary: {level!r}")
    return 1 if level is Logic.ONE else 0


def _bus(inputs, prefix, width):
    return sum(_bit(inputs, f"{prefix}{bit}") << bit for bit in range(width))


def _int(bits, start, width):
    result = 0
    for bit in range(width):
        level = bits[start + bit]
        if level is Logic.ONE or level == 1:
            result |= 1 << bit
        elif level is not Logic.ZERO and level != 0:
            raise AssertionError(f"non-binary DFF at {start + bit}: {level!r}")
    return result


def _uniform_state(spec, wdata=0, rdata=0, refresh=0):
    """A binary state with explicit data/refresh latch values."""
    bits = []
    for record in spec.dff:
        name = record["name"]
        if name.startswith("wdata"):
            value = (wdata >> int(name[len("wdata"):])) & 1
        elif name.startswith("rdata"):
            value = (rdata >> int(name[len("rdata"):])) & 1
        elif name.startswith("refresh") and name[7:].isdigit():
            value = (refresh >> int(name[len("refresh"):])) & 1
        else:
            value = 0
        bits.append(Logic.ONE if value else Logic.ZERO)
    return tuple(bits)


def oracle_step(state, inputs):
    """Independent integer reference; no NAND/Circuit/link evaluation here.

    Assumed priority refresh > CPU > DMA.  RAS is granted to any winner, CAS
    and data capture only to CPU/DMA, WE only to CPU.  Every DFF is captured on
    the same edge with clear dominant over load.
    """
    if len(state) != DC.SLICE_WIDTH:
        raise AssertionError(f"state width {len(state)} != {DC.SLICE_WIDTH}")
    old = [1 if level is Logic.ONE else 0 for level in state]
    old_address = _int(old, A0, DC.ADDRESS_BITS)
    clear = _bit(inputs, "io.clear")
    load = _bit(inputs, "io.load")
    req_cpu = _bit(inputs, "io.cpu_req")
    req_dma = _bit(inputs, "io.dma_req")
    req_refresh = _bit(inputs, "io.refresh_req")
    we = _bit(inputs, "io.we")
    address = _bus(inputs, "io.addr", DC.ADDRESS_BITS)
    data = _bus(inputs, "io.data", DC.DATA_BITS)

    cpu_grant = (1 - req_refresh) & req_cpu
    dma_grant = (1 - req_refresh) & (1 - req_cpu) & req_dma
    refresh_grant = req_refresh
    cpu_or_dma = cpu_grant | dma_grant
    any_grant = cpu_or_dma | refresh_grant
    conflict = ((req_refresh & req_cpu) | (req_refresh & req_dma)
                | (req_cpu & req_dma))
    unsupported = (req_refresh & req_cpu & req_dma) | (we & cpu_or_dma)
    we_gated = we & cpu_grant
    capture_w = we_gated
    capture_r = cpu_or_dma & (1 - we)
    ack = any_grant & (1 - old[BUSY])

    def captured(new, previous, enable=load):
        if clear:
            return 0
        return new if enable else previous

    result = []
    for bit in range(DC.ADDRESS_BITS):
        result.append(captured((address >> bit) & 1, old[A0 + bit]))
    for bit in range(DC.DATA_BITS):
        new = (data >> bit) & 1 if capture_w else old[W0 + bit]
        result.append(captured(new, old[W0 + bit]))
    for bit in range(DC.DATA_BITS):
        new = (data >> bit) & 1 if capture_r else old[R0 + bit]
        result.append(captured(new, old[R0 + bit]))
    result.append(captured(any_grant, old[RAS]))
    result.append(captured(cpu_or_dma, old[CAS]))
    result.append(captured(we_gated, old[WE_LATCH]))
    for bit in range(DC.ROW_BITS):
        result.append(captured(
            (old_address >> (OFFSET_BITS - DC.SUBROW_BITS + bit)) & 1,
            old[ROW0 + bit]))
    for bit in range(DC.COL_BITS):
        result.append(captured((old_address >> bit) & 1, old[COL0 + bit]))
    old_refresh = _int(old, REFRESH0, DC.REFRESH_BITS)
    refresh_next = (old_refresh + 1) & ((1 << DC.REFRESH_BITS) - 1)
    for bit in range(DC.REFRESH_BITS):
        result.append(captured((refresh_next >> bit) & 1,
                               old[REFRESH0 + bit],
                               enable=load & refresh_grant))
    for new, index in ((cpu_grant, ARB0), (dma_grant, ARB0 + 1),
                       (refresh_grant, ARB0 + 2), (ack, ACK),
                       (any_grant, BUSY), (conflict, CONFLICT),
                       (unsupported, UNSUPPORTED)):
        result.append(captured(new, old[index]))
    if len(result) != DC.SLICE_WIDTH:
        raise AssertionError(f"oracle produced {len(result)} bits")
    return tuple(Logic.ONE if bit else Logic.ZERO for bit in result)


class GateDramControlTests(unittest.TestCase):
    steps = 320
    trace_steps = 20

    @staticmethod
    def _spec():
        return DC.build_dram_control_slice()

    def test_structure_is_explicit_and_exporter_legal(self):
        spec = self._spec()
        self.assertEqual(spec.kind, DC.SLICE_KIND)
        self.assertEqual(spec.width, DC.SLICE_WIDTH)
        self.assertEqual(len(spec.dff), 148)
        self.assertEqual([name for name, _ in spec.circuits],
                         ["control", "io", "datapath"])
        gates = [len(circuit.gates) for _, circuit in spec.circuits]
        self.assertEqual(gates, [2502, 0, 302])
        self.assertEqual(sum(gates), 2804)
        self.assertEqual(spec.circuits[1][1].gates, [])

        phases = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            phases[kind] += 1
        self.assertEqual(phases, {"pre": 179, "mid": 2, "post": 148})
        self.assertEqual(len(spec.links), 329)

        self.assertEqual(spec.external_inputs, tuple(
            [f"io.addr{bit}" for bit in range(DC.ADDRESS_BITS)]
            + [f"io.data{bit}" for bit in range(DC.DATA_BITS)]
            + ["io.we", "io.cpu_req", "io.dma_req", "io.refresh_req",
               "io.load", "io.clear"]
        ))
        self.assertEqual(len(spec.external_inputs), 71)

        names = [record["name"] for record in spec.dff]
        d_wires = [record["d"] for record in spec.dff]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(len(set(d_wires)), len(d_wires))
        self.assertEqual(names[:DC.ADDRESS_BITS][0], "addr_latch0")
        self.assertEqual(names[W0], "wdata0")
        self.assertEqual(names[R0], "rdata0")
        self.assertEqual(names[RAS:ROW0], ["ras", "cas", "we_latch"])
        self.assertEqual(names[ARB0:ACK],
                         ["arb_cpu", "arb_dma", "arb_refresh"])
        self.assertEqual(names[ACK:], ["ack", "busy", "conflict",
                                       "unsupported"])
        self.assertTrue(all(record["q"] == record["name"]
                            for record in spec.dff))
        self.assertTrue(all(record["initial"] == 0 for record in spec.dff))
        self.assertTrue(all(record["hold"] == "control.$zero"
                            for record in spec.dff))
        self.assertTrue(all(record["clear"] == "io.clear"
                            for record in spec.dff))
        self.assertEqual(spec.dff[REFRESH0]["load"], "control.refresh_load")
        self.assertTrue(all(record["load"] == "io.load" for record in spec.dff
                            if not record["name"].startswith("refresh")))

        input_ports = {
            f"{name}.{port}" for name, circuit in spec.circuits
            for port in circuit.inputs
        }
        output_ports = {
            f"{name}.{port}" for name, circuit in spec.circuits
            for port in circuit.outputs
        }
        targets = [target for _, _, target in spec.links]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertTrue(set(targets) <= set(d_wires) | input_ports)
        self.assertEqual(set(targets) & set(d_wires), set(d_wires))
        for name, circuit in spec.circuits:
            if name == "io":
                # External ports are the io circuit's own inputs; they are
                # driven by the runner, not by an explicit link.
                self.assertEqual({f"io.{port}" for port in circuit.inputs},
                                 set(spec.external_inputs))
                continue
            for port in circuit.inputs:
                self.assertIn(f"{name}.{port}", targets)
        readable = set(names) | set(spec.external_inputs) | input_ports \
            | output_ports
        for kind, source, target in spec.links:
            self.assertIn(source, readable, f"unresolvable {kind} source")
            if target in d_wires:
                self.assertNotIn(source, d_wires)

    def test_driver_covers_declared_ports_and_control_patterns(self):
        external = set(self._spec().external_inputs)
        patterns = set()
        for step in range(self.steps):
            inputs = DC.dram_control_inputs(step)
            self.assertEqual(set(inputs), external)
            pattern = tuple(_bit(inputs, name) for name in (
                "io.we", "io.cpu_req", "io.dma_req", "io.refresh_req",
                "io.load", "io.clear"))
            patterns.add(pattern)
        self.assertIn((0, 1, 1, 1, 1, 0), patterns)   # triple conflict
        self.assertIn((1, 0, 1, 0, 1, 0), patterns)   # unsupported DMA write
        self.assertIn((0, 0, 0, 1, 1, 0), patterns)   # refresh only
        self.assertIn((0, 0, 0, 0, 0, 1), patterns)   # clear dominant
        self.assertIn((1, 1, 0, 0, 1, 0), patterns)   # CPU write

    def test_256_plus_steps_match_independent_oracle(self):
        spec = self._spec()
        state = DC.initial_state(spec)
        self.assertGreaterEqual(self.steps, 256)
        for step in range(self.steps):
            inputs = DC.dram_control_inputs(step)
            expected = oracle_step(state, inputs)
            state = DC.dram_control_reference(spec, inputs, state)
            self.assertEqual(state, expected, f"mismatch at step {step}")
        self.assertTrue(all(level in (Logic.ZERO, Logic.ONE)
                            for level in state))

    def test_geometry_matches_memory_block_and_touches_all_pages(self):
        spec = self._spec()
        self.assertEqual(DC.ROWS * DC.COLS, PAGES * PAGE_WORDS)
        self.assertEqual(DC.ROWS * DC.COLS * DC.DATA_BITS,
                         PAGES * PAGE_WORDS * DC.DATA_BITS)
        self.assertEqual(DC.MEMORY_WORDS, PAGES * PAGE_WORDS)
        self.assertEqual(DC.ADDRESS_BITS,
                         (PAGES * PAGE_WORDS - 1).bit_length())

        state = DC.initial_state(spec)
        pages, offsets, row_col_pairs = set(), set(), set()
        crossings = 0
        previous = None
        for step in range(256):
            inputs = DC.dram_control_inputs(step)
            # Control decodes the address captured by the previous edge.
            latched_before = _int(state, A0, DC.ADDRESS_BITS)
            state = DC.dram_control_reference(spec, inputs, state)
            address = _int(state, A0, DC.ADDRESS_BITS)
            row = _int(state, ROW0, DC.ROW_BITS)
            col = _int(state, COL0, DC.COL_BITS)
            expected_decode = 0 if _bit(inputs, "io.clear") else latched_before
            self.assertEqual(row * DC.COLS + col, expected_decode,
                             f"row/col decode at step {step}")
            pages.add(address // PAGE_WORDS)
            offsets.add(address % PAGE_WORDS)
            row_col_pairs.add((row, col))
            if previous is not None and previous % PAGE_WORDS == PAGE_WORDS - 1:
                if address % PAGE_WORDS == 0:
                    crossings += 1
            previous = address
        self.assertEqual(pages, set(range(PAGES)))
        self.assertIn(0, offsets)
        self.assertIn(PAGE_WORDS - 1, offsets)
        self.assertGreaterEqual(crossings, PAGES - 1)
        self.assertGreaterEqual(len(row_col_pairs), PAGES * 4)

    def test_refresh_does_not_disturb_cpu_or_dma_data_latches(self):
        spec = self._spec()
        initial = _uniform_state(spec, wdata=MASK50, rdata=0)
        for label, reqs, we in (
            ("cpu write", (1, 0, 0), 1),
            ("dma read", (0, 1, 0), 0),
        ):
            inputs = dict(DC.dram_control_inputs(12))
            inputs["io.cpu_req"] = Logic.ONE if reqs[0] else Logic.ZERO
            inputs["io.dma_req"] = Logic.ONE if reqs[1] else Logic.ZERO
            inputs["io.refresh_req"] = Logic.ONE if reqs[2] else Logic.ZERO
            inputs["io.we"] = Logic.ONE if we else Logic.ZERO
            inputs["io.clear"] = Logic.ZERO
            inputs["io.load"] = Logic.ONE
            data = _bus(inputs, "io.data", DC.DATA_BITS)
            after_access = DC.dram_control_reference(spec, inputs, initial)
            if label == "cpu write":
                self.assertEqual(_int(after_access, W0, DC.DATA_BITS), data)
                self.assertEqual(_int(after_access, R0, DC.DATA_BITS), 0)
            else:
                self.assertEqual(_int(after_access, R0, DC.DATA_BITS), data)
                self.assertEqual(_int(after_access, W0, DC.DATA_BITS), MASK50)

            refresh = dict(inputs)
            refresh["io.cpu_req"] = Logic.ZERO
            refresh["io.dma_req"] = Logic.ZERO
            refresh["io.refresh_req"] = Logic.ONE
            refresh["io.we"] = Logic.ONE
            for bit in range(DC.DATA_BITS):
                refresh[f"io.data{bit}"] = Logic.ONE
            after_refresh = DC.dram_control_reference(spec, refresh,
                                                      after_access)
            self.assertEqual(after_refresh[W0:R0], after_access[W0:R0])
            self.assertEqual(after_refresh[R0:FLAGS0], after_access[R0:FLAGS0])
            self.assertEqual(after_refresh[RAS], Logic.ONE)
            self.assertEqual(after_refresh[CAS], Logic.ZERO)
            self.assertEqual(after_refresh[WE_LATCH], Logic.ZERO)
            self.assertEqual(after_refresh[UNSUPPORTED], Logic.ZERO)
            self.assertEqual(_int(after_refresh, REFRESH0, DC.REFRESH_BITS), 1)

    def test_conflict_and_unsupported_are_explicit(self):
        spec = self._spec()
        state = DC.initial_state(spec)
        inputs = dict(DC.dram_control_inputs(1))
        next_state = DC.dram_control_reference(spec, inputs, state)
        self.assertEqual(next_state[CONFLICT], Logic.ONE)
        self.assertEqual(next_state[UNSUPPORTED], Logic.ONE)
        self.assertEqual(next_state[ARB0 + 2], Logic.ONE)
        self.assertEqual(next_state[ARB0], Logic.ZERO)
        self.assertEqual(next_state[ARB0 + 1], Logic.ZERO)
        self.assertEqual(next_state[WE_LATCH], Logic.ZERO)

        inputs = dict(DC.dram_control_inputs(5))  # CPU + DMA, no write
        next_state = DC.dram_control_reference(spec, inputs, state)
        self.assertEqual(next_state[CONFLICT], Logic.ONE)
        self.assertEqual(next_state[UNSUPPORTED], Logic.ZERO)
        self.assertEqual(next_state[ARB0], Logic.ONE)
        self.assertEqual(next_state[ARB0 + 1], Logic.ZERO)

    def test_clear_dominates_load_and_all_requests(self):
        spec = self._spec()
        state = _uniform_state(spec, wdata=MASK50, rdata=MASK50,
                               refresh=(1 << DC.REFRESH_BITS) - 1)
        inputs = dict(DC.dram_control_inputs(0))
        for name in ("io.cpu_req", "io.dma_req", "io.refresh_req", "io.we",
                     "io.load", "io.clear"):
            inputs[name] = Logic.ONE
        for bit in range(DC.ADDRESS_BITS):
            inputs[f"io.addr{bit}"] = Logic.ONE
        for bit in range(DC.DATA_BITS):
            inputs[f"io.data{bit}"] = Logic.ONE
        next_state = DC.dram_control_reference(spec, inputs, state)
        self.assertEqual(next_state, DC.initial_state(spec))
        self.assertTrue(all(level is Logic.ZERO for level in next_state))

    def test_twenty_step_trace_hash_is_stable(self):
        spec = self._spec()
        state = DC.initial_state(spec)
        for step in range(self.trace_steps):
            state = DC.dram_control_reference(spec,
                                              DC.dram_control_inputs(step),
                                              state)
        digest = CIN.state_hash(state)
        print(f"DRAM control {self.trace_steps}-step trace hash: {digest}")
        self.assertEqual(digest, TRACE_SHA256)


if __name__ == "__main__":
    unittest.main()
