"""Standalone guest I/O / extracode dispatch slice: structure, oracle, trace.

``native_supervisor`` is used only as a data-only oracle for the four vector
classes, the SHA-checked guest words and the explicit guest/host refusal
contract.  Nothing here executes guest code, host services, math or printing.
The sequential reference is ``gate_guest_io.guest_io_reference`` -> the shared
``cpu_internal_netlist._evaluate_linked`` evaluator; there is no second netlist
executor and no C# runner.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
import gate_guest_io as GIO  # noqa: E402
import native_supervisor as NS  # noqa: E402
from netlist import Logic  # noqa: E402

TRACE_SHA256 = (
    "61ea28f953fd7d7d73298a4e9ebe592d0e85366d4826c27befcefa1491a25f03"
)
STEPS = 36
TRACE_STEPS = 20

VECTOR_END = GIO.VECTOR_BITS
COMMAND_END = VECTOR_END + GIO.COMMAND_BITS
GUEST_WORD_END = COMMAND_END + GIO.GUEST_WORD_BITS
STATUS_END = GUEST_WORD_END + GIO.STATUS_BITS
IRQ_INDEX = STATUS_END
ACK_INDEX = IRQ_INDEX + 1
BUSY_INDEX = ACK_INDEX + 1
UNSUPPORTED_INDEX = BUSY_INDEX + 1
INSTALLED_INDEX = UNSUPPORTED_INDEX + 1
ACCOM_END = INSTALLED_INDEX + 1 + GIO.ACCOMMODATION_BITS


def _level(value) -> int:
    if value == Logic.ZERO:
        return 0
    if value == Logic.ONE:
        return 1
    raise AssertionError(f"Non-binary logic level: {value!r}")


def _bus_int(inputs: dict, name: str, width: int) -> int:
    value = 0
    for index in range(width):
        level = _level(inputs[f"io.{name}{index}"])
        value |= level << index
    return value


def _state_ints(state) -> dict:
    return {
        "vector": _bits_int(state, VECTOR_END, 0),
        "command": _bits_int(state, COMMAND_END, VECTOR_END),
        "guest_word": _bits_int(state, GUEST_WORD_END, COMMAND_END),
        "status": _bits_int(state, STATUS_END, GUEST_WORD_END),
        "irq": _level(state[IRQ_INDEX]),
        "ack": _level(state[ACK_INDEX]),
        "busy": _level(state[BUSY_INDEX]),
        "unsupported": _level(state[UNSUPPORTED_INDEX]),
        "installed": _level(state[INSTALLED_INDEX]),
        "accom": _bits_int(state, ACCOM_END, INSTALLED_INDEX + 1),
    }


def _bits_int(state, end: int, start: int) -> int:
    value = 0
    for index, level in enumerate(state[start:end]):
        value |= _level(level) << index
    return value


def _native_vector_class(vector: int):
    """Vector -> class through native_supervisor constants only."""
    if vector == NS.INTERNAL_VECTOR:
        return "140"
    if vector == NS.EXTERNAL_VECTOR:
        return "141"
    if vector == NS.native_extracode_vector(0x80):
        return "170"
    if vector == NS.native_extracode_vector(0x88):
        return "171"
    return None


def _native_guest_map() -> dict:
    """Data-only SHA-checked extraction map for the four known vectors."""
    vectors = []
    for index, vector in enumerate(GIO.KNOWN_VECTORS):
        word = GIO.GUEST_WORDS[index]
        opcode = None if vector in (NS.INTERNAL_VECTOR, NS.EXTERNAL_VECTOR) \
            else GIO.LONG_VECTOR_OPCODES[vector]
        vectors.append({
            "status": NS.GUEST_MAP_STATUS_EXTRACTED,
            "vector": vector,
            "opcode": opcode,
            "entry": vector,
            "words": [f"{word:012x}"],
            "sha256": sha256(word.to_bytes(6, "big")).hexdigest(),
            "return_ij": 3 if vector in (NS.INTERNAL_VECTOR,
                                         NS.EXTERNAL_VECTOR) else 2,
            "evidence": "standalone guest_io slice test vector",
        })
    return {
        "schema": NS.GUEST_MAP_SCHEMA,
        "verified": False,
        "installable": False,
        "control_bits": NS.GUEST_MAP_CONTROL_BITS_ABSENT,
        "word_encoding": "hex48-lowercase",
        "byte_format": "word48-be6",
        "vectors": vectors,
    }


def _irq_ack_status_oracle(previous: dict, inputs: dict) -> dict:
    """Independent Python contract oracle for one simultaneous DFF edge.

    It uses only integer values and the exported contract constants; it never
    calls ``_evaluate_linked``, the NAND circuits or any guest service.
    """
    valid = _level(inputs["io.valid"])
    ready = _level(inputs["io.ready"])
    clear = _level(inputs["io.clear"])
    install = _level(inputs["io.install"])
    vector_in = _bus_int(inputs, "vector", GIO.VECTOR_BITS)
    command_in = _bus_int(inputs, "command", GIO.COMMAND_BITS)
    word_in = _bus_int(inputs, "guest_word", GIO.GUEST_WORD_BITS)
    extracode = _bus_int(inputs, "extracode", GIO.EXTRACODE_BITS)

    guard = 1 - clear
    capture = valid & ready & guard
    known = 1 if _native_vector_class(previous["vector"]) is not None else 0
    supported = 1 if extracode in GIO.SUPPORTED_SHORT_EXTRACODES else 0
    command_capture = capture & known & supported
    ack = command_capture & previous["installed"]
    advance = ack
    guest_word_load = known & valid & previous["installed"] & guard
    busy = valid & (1 - ready) & known & guard
    unsupported_event = capture & (1 - supported)
    fault = 1 if (not known or not supported
                  or not previous["installed"]) else 0
    irq_event = capture & fault

    if clear:
        return {
            "vector": 0, "command": 0, "guest_word": 0, "status": 0,
            "irq": 0, "ack": 0, "busy": 0, "unsupported": 0,
            "installed": 0, "accom": 0,
        }
    status = (
        (known * GIO.ST_VECTOR_KNOWN)
        | (guest_word_load * GIO.ST_GUEST_WORD_SELECTED)
        | (command_capture * GIO.ST_COMMAND_LATCHED)
        | (busy * GIO.ST_BUSY)
        | (ack * GIO.ST_ACK)
        | (irq_event * GIO.ST_IRQ)
        | (unsupported_event * GIO.ST_UNSUPPORTED)
        | (advance * GIO.ST_ACCOMMODATION)
    )
    return {
        "vector": vector_in if capture else previous["vector"],
        "command": command_in if command_capture else previous["command"],
        "guest_word": word_in if guest_word_load else previous["guest_word"],
        "status": status,
        "irq": irq_event if irq_event else previous["irq"],
        "ack": ack,
        "busy": busy,
        "unsupported": unsupported_event,
        "installed": 1 if (previous["installed"] or install) else 0,
        "accom": (previous["accom"] + advance) & 0xFF,
    }


class GateGuestIoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = GIO.build_guest_io_slice()
        cls.entries = NS.load_guest_map(_native_guest_map())

    def _run(self, steps: int):
        state = GIO.guest_io_initial_state(self.spec)
        rows = []
        for step in range(steps):
            inputs = GIO.guest_io_inputs(step)
            previous = _state_ints(state)
            expected = _irq_ack_status_oracle(previous, inputs)
            state = GIO.guest_io_reference(self.spec, inputs, state)
            rows.append((step, inputs, previous, expected, _state_ints(state)))
        return rows

    def test_slice_structure_is_explicit(self):
        spec = self.spec
        self.assertEqual(spec.kind, GIO.SLICE_KIND)
        self.assertEqual(GIO.SLICE_KIND, "guest_io")
        self.assertEqual(spec.width, 165)
        self.assertEqual(GIO.SLICE_WIDTH, 165)
        self.assertEqual(len(spec.dff), GIO.SLICE_WIDTH)

        names = [name for name, _ in spec.circuits]
        self.assertEqual(names, ["guest_decode", "io", "counter"])
        self.assertGreater(len(spec.circuits[0][1].gates), 0)
        self.assertEqual(spec.circuits[1][1].gates, [])
        self.assertGreater(len(spec.circuits[2][1].gates), 0)

        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 68, "mid": 1, "post": 165})

        self.assertEqual(spec.external_inputs, GIO.external_port_names())
        self.assertEqual(len(spec.external_inputs), 155)
        self.assertTrue(all(name.startswith("io.") for name in spec.external_inputs))
        for name in ("io.vector0", "io.vector47", "io.command0", "io.command47",
                     "io.guest_word0", "io.guest_word47", "io.extracode0",
                     "io.extracode6", "io.ready", "io.valid", "io.clear",
                     "io.install"):
            self.assertIn(name, spec.external_inputs)

        dff_names = [record["name"] for record in spec.dff]
        self.assertEqual(len(set(dff_names)), len(dff_names))
        self.assertEqual(dff_names[0], "vector0")
        self.assertEqual(dff_names[VECTOR_END], "command0")
        self.assertEqual(dff_names[COMMAND_END], "guest_word0")
        self.assertEqual(dff_names[GUEST_WORD_END], "status0")
        self.assertEqual(dff_names[IRQ_INDEX:INSTALLED_INDEX + 1], list(GIO.FLAG_NAMES))
        self.assertEqual(dff_names[INSTALLED_INDEX + 1], "accom0")
        self.assertEqual(dff_names[-1], "accom7")

        for record in spec.dff[:VECTOR_END]:
            self.assertEqual(record["load"], "guest_decode.capture")
        for record in spec.dff[VECTOR_END:COMMAND_END]:
            self.assertEqual(record["load"], "guest_decode.command_capture")
        for record in spec.dff[COMMAND_END:GUEST_WORD_END]:
            self.assertEqual(record["load"], "guest_decode.gw_load")
        self.assertEqual(spec.dff[IRQ_INDEX]["hold"], "guest_decode.irq_hold")
        self.assertEqual(spec.dff[INSTALLED_INDEX]["load"], "io.install")
        self.assertTrue(all(record["clear"] == "io.clear" for record in spec.dff))

        # Exporter-style single-driver check: only circuit inputs and D wires
        # may be link targets, and every D wire is driven exactly once.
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
            for port, _ in circuit.outputs.items():
                self.assertNotIn(f"{name}.{port}", targets)
        # The io block is a pure pass-through: aliasing its input and output
        # wires is legal.  The other two blocks have dedicated gates.
        io_circuit = spec.circuit_map()["io"]
        self.assertEqual(set(io_circuit.inputs.values()),
                         set(io_circuit.outputs.values()))

        # The slice has no hosted engine, callback or guest executor in scope.
        public = set(dir(GIO))
        for forbidden in ("BlockIo", "DubnaIO", "UvuTransferEngine",
                          "TransferStep", "HostedMathService", "MachineCore"):
            self.assertNotIn(forbidden, public)

    def test_vector_decode_and_guest_word_latch_match_native_supervisor(self):
        rows = self._run(STEPS)
        self.assertGreaterEqual(len(rows), 32)
        digests = {entry.sha256 for entry in self.entries.values()}
        for step, inputs, previous, expected, actual in rows:
            class_index = (step % 6) % len(GIO.KNOWN_VECTORS)
            vector = GIO.KNOWN_VECTORS[class_index]
            self.assertIsNotNone(_native_vector_class(vector),
                                 f"step {step}: native class")
            entry = self.entries[vector]
            self.assertEqual(entry.words[0], GUEST_WORDS_LOCALLY[class_index])
            self.assertEqual(entry.sha256,
                             sha256(entry.words[0].to_bytes(6, "big")).hexdigest())

            # Decode observes the vector latched on the previous edge; the
            # known-class bit is checked against the native vector oracle.
            decoded_class = _native_vector_class(previous["vector"])
            bit0 = (actual["status"] >> (GIO.ST_VECTOR_KNOWN.bit_length() - 1)) & 1
            self.assertEqual(bit0, int(decoded_class is not None),
                             f"step {step}: vector decode")
            capture = _level(inputs["io.valid"]) & _level(inputs["io.ready"])
            if capture:
                self.assertEqual(actual["vector"], vector,
                                 f"step {step}: latched vector")
            else:
                self.assertEqual(actual["vector"], previous["vector"])

            # Guest words are captured verbatim from external ports, only
            # after an installed native vector class was decoded.  The word
            # digest must be one of the SHA-checked native map entries.
            if previous["installed"] and decoded_class is not None:
                # The decode sees the previous vector, while the word itself
                # comes from this edge's external guest_word ports.
                current_word = _bus_int(inputs, "guest_word",
                                        GIO.GUEST_WORD_BITS)
                self.assertEqual(actual["guest_word"], current_word,
                                 f"step {step}: guest-word latch")
                self.assertIn(
                    sha256(current_word.to_bytes(6, "big")).hexdigest(), digests)
            self.assertEqual(actual["guest_word"], expected["guest_word"],
                             f"step {step}: guest-word oracle")

    def test_irq_ack_status_match_independent_python_oracle(self):
        rows = self._run(STEPS)
        self.assertGreaterEqual(len(rows), 32)
        for step, _, _, expected, actual in rows:
            for field in ("vector", "command", "guest_word", "status",
                          "irq", "ack", "busy", "unsupported", "installed",
                          "accom"):
                self.assertEqual(actual[field], expected[field],
                                 f"step {step} {field}")

    def test_unsupported_extracode_is_explicit_not_zero_command(self):
        state = GIO.guest_io_initial_state(self.spec)
        for step in range(4):
            state = GIO.guest_io_reference(self.spec, GIO.guest_io_inputs(step),
                                           state)
        before = _state_ints(state)
        self.assertGreater(before["command"], 0)

        for step, code in enumerate(GIO.UNSUPPORTED_EXTRACODES + (0o70,)):
            inputs = dict(GIO.guest_io_inputs(4 + step))
            for index in range(GIO.EXTRACODE_BITS):
                inputs[f"io.extracode{index}"] = (
                    Logic.ONE if (code >> index) & 1 else Logic.ZERO)
            inputs["io.ready"] = Logic.ONE
            state = GIO.guest_io_reference(self.spec, inputs, state)
            current = _state_ints(state)
            self.assertEqual(current["unsupported"], 1, f"*{code:o} unsupported")
            self.assertEqual(current["status"] & GIO.ST_UNSUPPORTED,
                             GIO.ST_UNSUPPORTED)
            self.assertEqual(current["ack"], 0, f"*{code:o} must not ack")
            self.assertEqual(current["irq"], 1, f"*{code:o} diagnostic IRQ")
            self.assertEqual(current["accom"], before["accom"],
                             f"*{code:o} must not accommodate")
            self.assertEqual(current["command"], before["command"],
                             f"*{code:o} must not become a zero command")
            self.assertGreater(current["command"], 0)

    def test_hosted_services_are_not_executed(self):
        # The refusal lives in the data-only supervisor adapter; our slice
        # never imports or calls it.  Calling the unbound refusal methods on a
        # dummy owner proves there is no hidden host path in that contract.
        for method in ("execute_guest", "call_host_service"):
            with self.assertRaises(NS.GuestExecutionRefused):
                getattr(NS.NativeSupervisor, method)(object())
        source = (SIM / "chips" / "gate_guest_io.py").read_text(encoding="utf-8")
        imports = [line.strip() for line in source.splitlines()
                   if line.strip().startswith(("import ", "from "))]
        self.assertTrue(imports)
        for line in imports:
            for forbidden in ("block_io", "uvu_transfer", "harness",
                              "native_supervisor"):
                self.assertNotIn(forbidden, line, f"hosted import: {line}")
        self.assertNotIn("execute_guest(", source)
        self.assertNotIn("BlockIo", dir(GIO))
        self.assertNotIn("UvuTransferEngine", dir(GIO))

        state = GIO.guest_io_initial_state(self.spec)
        for step, code in enumerate(HOSTED_CODES):
            inputs = dict(GIO.guest_io_inputs(step))
            for index in range(GIO.EXTRACODE_BITS):
                inputs[f"io.extracode{index}"] = (
                    Logic.ONE if (code >> index) & 1 else Logic.ZERO)
            inputs["io.ready"] = Logic.ONE
            before = _state_ints(state)
            state = GIO.guest_io_reference(self.spec, inputs, state)
            after = _state_ints(state)
            self.assertEqual(after["unsupported"], 1, f"*{code:o}")
            self.assertEqual(after["ack"], 0, f"*{code:o}")
            self.assertEqual(after["command"], before["command"], f"*{code:o}")
            self.assertEqual(after["accom"], before["accom"], f"*{code:o}")

    def test_clear_dominates_load_hold_and_install(self):
        state = GIO.guest_io_initial_state(self.spec)
        for step in range(6):
            state = GIO.guest_io_reference(self.spec, GIO.guest_io_inputs(step),
                                           state)
        self.assertTrue(any(level == Logic.ONE for level in state))

        for ready, valid, install in ((Logic.ONE, Logic.ONE, Logic.ONE),
                                      (Logic.ZERO, Logic.ONE, Logic.ZERO),
                                      (Logic.ONE, Logic.ZERO, Logic.ONE)):
            inputs = dict(GIO.guest_io_inputs(6))
            inputs["io.clear"] = Logic.ONE
            inputs["io.ready"] = ready
            inputs["io.valid"] = valid
            inputs["io.install"] = install
            cleared = GIO.guest_io_reference(self.spec, inputs, state)
            self.assertEqual(cleared, (Logic.ZERO,) * GIO.SLICE_WIDTH)

    def test_installed_flag_does_not_invent_guest_math(self):
        inputs = dict(GIO.guest_io_inputs(2))
        inputs["io.install"] = Logic.ZERO
        inputs["io.ready"] = Logic.ONE
        first = GIO.guest_io_reference(self.spec, inputs,
                                       GIO.guest_io_initial_state(self.spec))
        self.assertEqual(_level(first[INSTALLED_INDEX]), 0)

        # Changing the guest word content alone cannot change the install flag
        # or command/status arithmetic; the word is only captured on ports.
        changed = dict(inputs)
        for index in range(GIO.GUEST_WORD_BITS):
            changed[f"io.guest_word{index}"] = (
                Logic.ONE if inputs[f"io.guest_word{index}"] == Logic.ZERO
                else Logic.ZERO)
        second = GIO.guest_io_reference(self.spec, changed,
                                        GIO.guest_io_initial_state(self.spec))
        self.assertEqual(_level(second[INSTALLED_INDEX]), 0)
        self.assertEqual(_bits_int(second, COMMAND_END, VECTOR_END),
                         _bits_int(first, COMMAND_END, VECTOR_END))
        self.assertEqual(_bits_int(second, STATUS_END, GUEST_WORD_END),
                         _bits_int(first, STATUS_END, GUEST_WORD_END))
        self.assertEqual(_bits_int(second, ACCOM_END, INSTALLED_INDEX + 1),
                         _bits_int(first, ACCOM_END, INSTALLED_INDEX + 1))

        installed_inputs = dict(changed)
        installed_inputs["io.install"] = Logic.ONE
        latched = GIO.guest_io_reference(self.spec, installed_inputs,
                                         GIO.guest_io_initial_state(self.spec))
        self.assertEqual(_level(latched[INSTALLED_INDEX]), 1)
        # Install only enables selection; the word is captured on the next
        # edge, from the ports, with no arithmetic or host computation.
        capture_inputs = dict(installed_inputs)
        capture_inputs["io.install"] = Logic.ZERO
        third = GIO.guest_io_reference(self.spec, capture_inputs, latched)
        self.assertEqual(_level(third[INSTALLED_INDEX]), 1)
        self.assertEqual(_bits_int(third, GUEST_WORD_END, COMMAND_END),
                         _bus_int(capture_inputs, "guest_word",
                                  GIO.GUEST_WORD_BITS))
        self.assertEqual(_level(third[UNSUPPORTED_INDEX]), 0)

    def test_python_state_trace_hash(self):
        state = GIO.guest_io_initial_state(self.spec)
        trace = []
        for step in range(TRACE_STEPS):
            state = GIO.guest_io_reference(self.spec, GIO.guest_io_inputs(step),
                                           state)
            trace.append(CIN.state_hash(state))
        digest = trace[-1]
        print(f"guest_io_width={GIO.SLICE_WIDTH}")
        print(f"guest_io_trace_sha256={digest}")
        self.assertEqual(len(trace), TRACE_STEPS)
        self.assertTrue(all(len(value) == 64 for value in trace))
        self.assertEqual(digest, TRACE_SHA256)


GUEST_WORDS_LOCALLY = GIO.GUEST_WORDS
HOSTED_CODES = GIO.HOSTED_EXTRACODES


if __name__ == "__main__":
    unittest.main()
