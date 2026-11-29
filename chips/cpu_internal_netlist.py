"""Gate-level CPU-internal slices used by the C# sequential gate runner.

Each slice is an explicit, acyclic NAND datapath with explicit DFF capture and
explicit inter-block links.  Current slices:

``adder``
    adder -> load/hold/clear register -> DFF.
``kh``
    K/H instruction-address next-state -> the same register contract -> DFF.
``fetch_decode``
    K/H next-state plus 24-bit fetch latch and NAND field decode, captured in
    DFF records that own K/H/W/opcode/address/register/long.
``memory``
    Logical page map/protection plus an eight-word, 50-bit addressable array.
    This is not DRAM: RAS/CAS, refresh, timing and pinout are absent.

These are *slices*, not a complete CPU: there is no instruction execution,
I/O or guest boot.  All storage is in DFF records; the NAND graph itself has
no combinational feedback.  Timing stays ``unknown`` and nothing here is
claimed as an electrically qualified or verified machine.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import Circuit, Logic, logic  # noqa: E402
from sequential import build_register_circuit  # noqa: E402

SCHEMA = "besm6-cpu-internal-slice-v1"
MASK15 = (1 << 15) - 1
MEMORY_WORDS = 8
MEMORY_WORD_BITS = 50
MEMORY_SELECT_BITS = 3
MEMORY_INITIAL_PAGES = tuple((page * 7 + 3) % 32 for page in range(32))
MEMORY_WIDTH = (
    len(MEMORY_INITIAL_PAGES) * 5 + len(MEMORY_INITIAL_PAGES)
    + 15 + 15 + 1 + MEMORY_WORDS * MEMORY_WORD_BITS + MEMORY_WORD_BITS
)


@dataclass(frozen=True)
class SliceSpec:
    width: int
    circuits: tuple  # (id, Circuit)
    links: tuple     # (kind, source, target)
    dff: tuple       # dicts with name/d/q/load/hold/clear/initial
    external_inputs: tuple
    kind: str = "adder"
    front_blocks: int = 1
    # Circuits [0, early_blocks) are evaluated before the early link phase.
    # The remaining front circuits are evaluated after that phase and before
    # the ordinary mid links.  Zero preserves the single-phase v2 behaviour.
    early_blocks: int = 0

    def circuit_map(self):
        return dict(self.circuits)


def build_slice(width: int = 4) -> SliceSpec:
    """Build adder -> register -> DFF with explicit links between the blocks."""
    if type(width) is not int or not 1 <= width <= 52:
        raise ValueError("width must be an integer in 1..52")

    from netlist import build_adder

    adder = build_adder(width)
    register = build_register_circuit(width)

    links = []
    dff = []
    for index in range(width):
        # Pre links read captured state before combinational gates evaluate.
        links.append(("pre", f"q{index}", f"adder.a{index}"))
        links.append(("pre", f"q{index}", f"reg.q{index}"))
        # Mid links are applied after the adder block's gates and before the
        # register block's gates, so no stale sum is sampled.
        links.append(("mid", f"adder.sum{index}", f"reg.d{index}"))
        links.append(("post", f"reg.next{index}", f"d{index}"))
        dff.append({
            "name": f"q{index}",
            "d": f"d{index}",
            "q": f"q{index}",
            # The register's NAND network already resolves load/hold/clear into
            # ``next``; the DFF itself is a transparent D capture.
            "load": "reg.$one",
            "hold": "reg.$zero",
            "clear": "reg.$zero",
            "initial": 0,
        })

    external = tuple([f"adder.b{index}" for index in range(width)]
                     + ["adder.cin", "reg.load", "reg.clear"])
    return SliceSpec(
        width=width,
        circuits=(("adder", adder), ("reg", register)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind="adder",
    )


def build_kh_slice() -> SliceSpec:
    """Build the 15-bit K + 1-bit H fetch next-state path through a register.

    K/H ownership stays in the DFF records of this slice; the existing
    ``FetchUnit`` integer methods are used only as an independent oracle.  No
    memory word is read and no guest instruction is executed here.
    """
    from frontend import build_kh_circuit

    kh = build_kh_circuit()
    register = build_register_circuit(16)
    width = 16

    links = []
    dff = []
    for index in range(15):
        links.append(("pre", f"q{index}", f"kh.k{index}"))
    links.append(("pre", "h", "kh.h"))
    for index in range(width):
        links.append(("pre", f"q{index}" if index < 15 else "h",
                      f"reg.q{index}"))
    for index in range(15):
        links.append(("mid", f"kh.k_next{index}", f"reg.d{index}"))
    links.append(("mid", "kh.h_next", "reg.d15"))
    for index in range(15):
        links.append(("post", f"reg.next{index}", f"d{index}"))
        dff.append({
            "name": f"q{index}",
            "d": f"d{index}",
            "q": f"q{index}",
            "load": "reg.$one",
            "hold": "reg.$zero",
            "clear": "reg.$zero",
            "initial": 0,
        })
    links.append(("post", "reg.next15", "dh"))
    dff.append({
        "name": "h",
        "d": "dh",
        "q": "h",
        "load": "reg.$one",
        "hold": "reg.$zero",
        "clear": "reg.$zero",
        "initial": 0,
    })

    external = tuple(["kh.branch"]
                     + [f"kh.branch_addr{index}" for index in range(15)]
                     + ["reg.load", "reg.clear"])
    return SliceSpec(
        width=width,
        circuits=(("kh", kh), ("reg", register)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind="kh",
    )


def build_fetch_decode_slice() -> SliceSpec:
    """Build K/H next-state plus fetch latch and instruction field decode.

    The 24-bit half-word is latched into W DFFs; the decode NAND network reads
    the previous W through pre links, so the decoded opcode/address/register
    fields describe the half-word that was valid at the start of the step.  The
    fresh half-word and K/H next state are captured together at the edge.  No
    memory, execution or I/O is involved.
    """
    from decode_block import build_decode_circuit
    from frontend import build_kh_circuit
    from netlist import Circuit

    kh = build_kh_circuit()
    decode = build_decode_circuit()

    fetch_input = Circuit("fetch-input")
    word = fetch_input.input_bus("w", 24)
    fetch_input.output_bus("w", word)

    control = Circuit("fetch-control")
    control.input("load")
    control.input("clear")

    links = []
    dff = []

    def capture(name, source):
        data = f"d{name}"
        links.append(("post", source, data))
        dff.append({
            "name": name,
            "d": data,
            "q": name,
            "load": "control.load",
            "hold": "control.$zero",
            "clear": "control.clear",
            "initial": 0,
        })

    for index in range(15):
        links.append(("pre", f"k{index}", f"kh.k{index}"))
        capture(f"k{index}", f"kh.k_next{index}")
    links.append(("pre", "h", "kh.h"))
    capture("h", "kh.h_next")

    for index in range(24):
        links.append(("pre", f"w{index}", f"decode.h{index}"))
        capture(f"w{index}", f"fetch_input.w{index}")

    for index in range(7):
        capture(f"op{index}", f"decode.op{index}")
    for index in range(15):
        capture(f"ea{index}", f"decode.addr{index}")
    for index in range(4):
        capture(f"reg{index}", f"decode.reg{index}")
    capture("long", "decode.long")

    external = tuple(["kh.branch"]
                     + [f"kh.branch_addr{index}" for index in range(15)]
                     + [f"fetch_input.w{index}" for index in range(24)]
                     + ["control.load", "control.clear"])
    return SliceSpec(
        width=len(dff),
        circuits=(("kh", kh), ("decode", decode),
                  ("fetch_input", fetch_input), ("control", control)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind="fetch_decode",
    )


def build_memory_slice() -> SliceSpec:
    """Build page mapping/protection plus an 8-word x 50-bit DFF array.

    RP/RZ, the address register, the translated address/protection latches,
    the word array and the read-out register are owned only by DFF records.
    The NAND mapping circuit is the existing `build_mapping_circuit()`; word
    write enable and read-out are explicit NAND decode/mux trees.  This is a
    logical address/data slice, not DRAM: no RAS/CAS, refresh, gate delays,
    pinout or electrical BOM is implied.
    """
    from memory_block import PAGE_BITS, PAGES, build_mapping_circuit
    from netlist import Circuit, and2, mux2, not1

    mapping = build_mapping_circuit()

    word_select = Circuit("mem-word-select")
    select = word_select.input_bus("a", MEMORY_SELECT_BITS)
    write = word_select.input("write")
    for word in range(MEMORY_WORDS):
        terms = [
            select[bit] if (word >> bit) & 1 else not1(word_select, select[bit])
            for bit in range(MEMORY_SELECT_BITS)
        ]
        matched = terms[0]
        for term in terms[1:]:
            matched = and2(word_select, matched, term)
        word_select.output(f"we{word}", and2(word_select, matched, write))

    read_out = Circuit("mem-read-out")
    read_select = read_out.input_bus("sel", MEMORY_SELECT_BITS)
    words = tuple(read_out.input_bus(f"w{word}", MEMORY_WORD_BITS)
                  for word in range(MEMORY_WORDS))
    for bit in range(MEMORY_WORD_BITS):
        layer = [words[word][bit] for word in range(MEMORY_WORDS)]
        for level in range(MEMORY_SELECT_BITS):
            layer = [
                mux2(read_out, read_select[level], layer[i], layer[i + 1])
                for i in range(0, len(layer), 2)
            ]
        read_out.output(f"d{bit}", layer[0])

    io = Circuit("mem-io")
    address = io.input_bus("a", 15)
    data = io.input_bus("d", MEMORY_WORD_BITS)
    protection = io.input_bus("rz", PAGES)
    for name in ("write", "load_addr", "load_rz", "clear"):
        io.input(name)

    links = []
    dff = []

    def capture(name, source, load, initial=0):
        data_name = f"d{name}"
        links.append(("post", source, data_name))
        dff.append({
            "name": name,
            "d": data_name,
            "q": name,
            "load": load,
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0 if initial is None else initial,
        })

    # RP is identity-independent on purpose: the fixed non-trivial assignment
    # below exercises the whole 32:1 NAND page mux instead of a wire-through.
    # It is held; only clear can reset it, and the deterministic trace never
    # asserts clear.
    for page in range(PAGES):
        for bit in range(PAGE_BITS):
            capture(f"rp{page}b{bit}", "io.$zero", "io.$zero",
                    (MEMORY_INITIAL_PAGES[page] >> bit) & 1)
    for page in range(PAGES):
        capture(f"rz{page}", f"io.rz{page}", "io.load_rz")
    for bit in range(15):
        capture(f"addr{bit}", f"io.a{bit}", "io.load_addr")
    for bit in range(15):
        capture(f"phys{bit}", f"mapping.physical15{bit}", "io.$one")
    capture("prot", "mapping.protected", "io.$one")
    for word in range(MEMORY_WORDS):
        for bit in range(MEMORY_WORD_BITS):
            capture(f"word{word}b{bit}", f"io.d{bit}",
                    f"word_select.we{word}")
    for bit in range(MEMORY_WORD_BITS):
        capture(f"dout{bit}", f"read_out.d{bit}", "io.$one")

    for bit in range(15):
        links.append(("pre", f"io.a{bit}", f"mapping.addr15{bit}"))
    for page in range(PAGES):
        for bit in range(PAGE_BITS):
            links.append(("pre", f"rp{page}b{bit}", f"mapping.p{page}{bit}"))
    for page in range(PAGES):
        links.append(("pre", f"rz{page}", f"mapping.prot32{page}"))
    for word in range(MEMORY_WORDS):
        for bit in range(MEMORY_WORD_BITS):
            links.append(("pre", f"word{word}b{bit}",
                          f"read_out.w{word}{bit}"))
    links.append(("pre", "io.write", "word_select.write"))
    for bit in range(MEMORY_SELECT_BITS):
        links.append(("mid", f"mapping.physical15{bit}",
                      f"word_select.a{bit}"))
        links.append(("mid", f"mapping.physical15{bit}",
                      f"read_out.sel{bit}"))

    external = tuple(
        [f"io.a{bit}" for bit in range(15)]
        + [f"io.d{bit}" for bit in range(MEMORY_WORD_BITS)]
        + [f"io.rz{page}" for page in range(PAGES)]
        + ["io.write", "io.load_addr", "io.load_rz", "io.clear"]
    )
    return SliceSpec(
        width=len(dff),
        circuits=(("mapping", mapping), ("word_select", word_select),
                  ("read_out", read_out), ("io", io)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind="memory",
    )


def step_inputs(step: int, spec: SliceSpec) -> dict:
    """Deterministic input pattern shared by the Python and C# runners."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    result = {}
    if spec.kind == "adder":
        for index in range(spec.width):
            result[f"adder.b{index}"] = Logic.ONE if ((step + index) & 1) else Logic.ZERO
        result["adder.cin"] = Logic.ONE if (step & 1) else Logic.ZERO
    elif spec.kind in ("kh", "fetch_decode"):
        result["kh.branch"] = Logic.ONE if step % 5 == 3 else Logic.ZERO
        for index in range(15):
            all_ones = step % 13 == 0
            bit = 1 if all_ones or ((step + 3 * index) & 1) else 0
            result[f"kh.branch_addr{index}"] = Logic.ONE if bit else Logic.ZERO
        if spec.kind == "fetch_decode":
            for index in range(24):
                bit = 1 if ((step * 3 + index * 5) & 3) else 0
                result[f"fetch_input.w{index}"] = Logic.ONE if bit else Logic.ZERO
    elif spec.kind == "memory":
        from memory_block import PAGES

        address = ((step // 8) % 32) * 1024 + ((step * 37) & 0x3FF)
        data = (step * 0x2545F4914F6CDD1D) & ((1 << MEMORY_WORD_BITS) - 1)
        for bit in range(15):
            result[f"io.a{bit}"] = (
                Logic.ONE if (address >> bit) & 1 else Logic.ZERO)
        for bit in range(MEMORY_WORD_BITS):
            result[f"io.d{bit}"] = (
                Logic.ONE if (data >> bit) & 1 else Logic.ZERO)
        for page in range(PAGES):
            bit = 1 if ((step // 4 + page) % 7) == 0 else 0
            result[f"io.rz{page}"] = Logic.ONE if bit else Logic.ZERO
        result["io.write"] = Logic.ZERO if step % 3 == 0 else Logic.ONE
        result["io.load_addr"] = Logic.ONE
        result["io.load_rz"] = Logic.ONE
        result["io.clear"] = Logic.ZERO
        return result
    else:
        raise ValueError(f"Unknown slice kind: {spec.kind}")
    load = "control.load" if spec.kind == "fetch_decode" else "reg.load"
    clear = "control.clear" if spec.kind == "fetch_decode" else "reg.clear"
    result[load] = Logic.ZERO if step % 7 == 0 else Logic.ONE
    result[clear] = Logic.ONE if step % 11 == 0 else Logic.ZERO
    return result


def kh_next_reference(k: int, h: int, branch: int, branch_address: int):
    """Independent integer oracle for the K/H NAND next-state function."""
    if k not in range(MASK15 + 1) or branch_address not in range(MASK15 + 1):
        raise ValueError("K and branch address must fit 15 bits")
    if h not in (0, 1) or branch not in (0, 1):
        raise ValueError("H and branch must be bits")
    if branch:
        return branch_address, 0
    if h:
        return (k + 1) & MASK15, 0
    return k, 1


def _capture_next(d: Logic, load: Logic, hold: Logic, clear: Logic, old: Logic) -> Logic:
    """Independent four-state next-state reference for one DFF."""

    def options(level):
        return (0, 1) if level in (Logic.X, Logic.Z) else (level.value,)

    outcomes = set()
    for clear_bit in options(clear):
        for hold_bit in options(hold):
            for load_bit in options(load):
                for data_bit in options(d):
                    for old_bit in options(old):
                        if clear_bit:
                            outcomes.add(0)
                        elif hold_bit:
                            outcomes.add(old_bit)
                        elif load_bit:
                            outcomes.add(data_bit)
                        else:
                            outcomes.add(old_bit)
    if outcomes == {0}:
        return Logic.ZERO
    if outcomes == {1}:
        return Logic.ONE
    return Logic.X


def _evaluate_linked(spec, circuits, inputs, q):
    """Python mirror of the C# v2 link phases and simultaneous DFF capture.

    Pre links are applied before block 0 gates, mid links between block 0 and
    later blocks, and post links after every block.  Circuit inputs are the
    only link targets except DFF D wires, so a circuit can be re-evaluated
    from its resolved inputs without a second executor.
    """
    q_index = {record["q"]: index for index, record in enumerate(spec.dff)}
    levels = {}

    def read(endpoint):
        if endpoint in q_index:
            return q[q_index[endpoint]]
        if endpoint in levels:
            return levels[endpoint]
        if "." in endpoint:
            name, port = endpoint.split(".", 1)
            if name in circuits:
                if port == "$zero":
                    return Logic.ZERO
                if port == "$one":
                    return Logic.ONE
        raise ValueError(f"Cannot read endpoint: {endpoint}")

    for name, level in inputs.items():
        levels[name] = logic(level)

    phases = {kind: [] for kind in ("pre", "early", "mid", "post")}
    for kind, source, target in spec.links:
        phases[kind].append((source, target))

    for source, target in phases["pre"]:
        levels[target] = read(source)

    def evaluate_blocks(first, stop):
        for block in range(first, stop):
            name, circuit = spec.circuits[block]
            values = circuit.evaluate({
                port: read(f"{name}.{port}") for port in circuit.inputs
            })
            for port, level in values.items():
                levels[f"{name}.{port}"] = level

    front = max(1, min(getattr(spec, "front_blocks", 1), len(spec.circuits)))
    early = max(0, min(getattr(spec, "early_blocks", 0), front))
    evaluate_blocks(0, early)
    for source, target in phases["early"]:
        levels[target] = read(source)
    evaluate_blocks(early, front)
    for source, target in phases["mid"]:
        levels[target] = read(source)
    evaluate_blocks(front, len(spec.circuits))
    for source, target in phases["post"]:
        levels[target] = read(source)

    return tuple(
        _capture_next(read(record["d"]), read(record["load"]),
                      read(record["hold"]), read(record["clear"]), q[index])
        for index, record in enumerate(spec.dff)
    )


class GateMachineReference:
    """Python reference for the v2 C# gate machine.

    It evaluates the original ``Circuit`` objects directly; it does not parse
    the exported binary.  A matching C# hash therefore checks both the export
    and the sequential runner, not two copies of one executor.
    """

    def __init__(self, spec: SliceSpec):
        self.spec = spec
        self.circuits = spec.circuit_map()
        initial_levels = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X}
        self.q = tuple(initial_levels[record["initial"]]
                       for record in spec.dff)
        self.steps = 0

    def state(self):
        return self.q

    def step(self, inputs=None):
        inputs = step_inputs(self.steps, self.spec) if inputs is None else inputs
        if self.spec.kind == "adder":
            self._step_adder(inputs)
        elif self.spec.kind == "kh":
            self._step_kh(inputs)
        elif self.spec.kind == "fetch_decode":
            self._step_fetch_decode(inputs)
        elif self.spec.kind == "memory":
            self.q = _evaluate_linked(self.spec, self.circuits, inputs, self.q)
        else:
            raise ValueError(f"Unknown slice kind: {self.spec.kind}")
        self.steps += 1
        return self.q

    def _step_adder(self, inputs):
        adder = self.circuits["adder"]
        register = self.circuits["reg"]
        adder_inputs = {
            f"a{index}": self.q[index] for index in range(self.spec.width)
        }
        adder_inputs.update({
            f"b{index}": inputs[f"adder.b{index}"] for index in range(self.spec.width)
        })
        adder_inputs["cin"] = inputs["adder.cin"]
        sums = adder.evaluate(adder_inputs)

        reg_inputs = {
            f"d{index}": sums[f"sum{index}"] for index in range(self.spec.width)
        }
        reg_inputs.update({
            f"q{index}": self.q[index] for index in range(self.spec.width)
        })
        reg_inputs["load"] = inputs["reg.load"]
        reg_inputs["clear"] = inputs["reg.clear"]
        next_bits = register.evaluate(reg_inputs)
        self.q = tuple(
            _capture_next(next_bits[f"next{index}"],
                          Logic.ONE, Logic.ZERO, Logic.ZERO,
                          self.q[index])
            for index in range(self.spec.width)
        )

    def _step_kh(self, inputs):
        kh = self.circuits["kh"]
        register = self.circuits["reg"]
        kh_inputs = {f"k{index}": self.q[index] for index in range(15)}
        kh_inputs["h"] = self.q[15]
        kh_inputs["branch"] = inputs["kh.branch"]
        kh_inputs.update({
            f"branch_addr{index}": inputs[f"kh.branch_addr{index}"]
            for index in range(15)
        })
        next_kh = kh.evaluate(kh_inputs)

        reg_inputs = {
            f"d{index}": next_kh[f"k_next{index}"] for index in range(15)
        }
        reg_inputs["d15"] = next_kh["h_next"]
        reg_inputs.update({f"q{index}": self.q[index] for index in range(16)})
        reg_inputs["load"] = inputs["reg.load"]
        reg_inputs["clear"] = inputs["reg.clear"]
        next_bits = register.evaluate(reg_inputs)
        self.q = tuple(
            _capture_next(next_bits[f"next{index}"],
                          Logic.ONE, Logic.ZERO, Logic.ZERO,
                          self.q[index])
            for index in range(16)
        )

    def _step_fetch_decode(self, inputs):
        kh = self.circuits["kh"]
        decode = self.circuits["decode"]
        kh_inputs = {f"k{index}": self.q[index] for index in range(15)}
        kh_inputs["h"] = self.q[15]
        kh_inputs["branch"] = inputs["kh.branch"]
        kh_inputs.update({
            f"branch_addr{index}": inputs[f"kh.branch_addr{index}"]
            for index in range(15)
        })
        next_kh = kh.evaluate(kh_inputs)
        decoded = decode.evaluate({
            f"h{index}": self.q[16 + index] for index in range(24)
        })

        values = {}
        for index in range(15):
            values[f"k{index}"] = next_kh[f"k_next{index}"]
        values["h"] = next_kh["h_next"]
        for index in range(24):
            values[f"w{index}"] = inputs[f"fetch_input.w{index}"]
        for index in range(7):
            values[f"op{index}"] = decoded[f"op{index}"]
        for index in range(15):
            values[f"ea{index}"] = decoded[f"addr{index}"]
        for index in range(4):
            values[f"reg{index}"] = decoded[f"reg{index}"]
        values["long"] = decoded["long"]

        load = inputs["control.load"]
        clear = inputs["control.clear"]
        self.q = tuple(
            _capture_next(values[record["name"]], load, Logic.ZERO, clear, old)
            for record, old in zip(self.spec.dff, self.q)
        )


def state_hash(levels) -> str:
    token = "".join(
        {Logic.ZERO: "0", Logic.ONE: "1", Logic.X: "X", Logic.Z: "Z"}[logic(level)]
        for level in levels
    )
    return hashlib.sha256(token.encode("ascii")).hexdigest()
