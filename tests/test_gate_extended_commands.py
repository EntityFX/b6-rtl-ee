"""Gate-command parity for the expanded Dhrystone-critical subset.

Python is the toolchain here: it exports one deterministic composite NetList
and computes an independent trace for the seeded gate state.  The actual gate
run is C# ``GateSimCSharp --machine-command``; it evaluates the exported NAND/
DFF NetList only and never calls an ISA executor.  The functional dispatcher
supplies expectations for a few architectural fields, but is not in the gate
path.

The commands covered are ``utm``, ``ati``, ``ita``, ``uj``, ``uza``, ``u1a``,
``vlm``, ``stop``, ``asn``, ``ntr`` and the 15 arithmetic/exponent opcodes whose
NAND datapaths are now inside the composite.  ``asn`` and every newly added
opcode must retire without a gate trap; multiply/divide stay explicit traps and
are therefore not listed here.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
sys.path.insert(0, str(SIM / "tests"))

import cpu_internal_netlist as CIN  # noqa: E402
from decoder import all_opcodes  # noqa: E402
import export_gate_machine as EGM  # noqa: E402
import gate_composite as COMP  # noqa: E402
from netlist import Logic  # noqa: E402

STEPS = 7
ACCUMULATOR = 0x123456789ABC
Y_VALUE = 0xAAAAAAAAAAAA
M2_SENTINEL = 0x2222


@dataclass(frozen=True)
class _Case:
    name: str
    half: int
    address: int
    accumulator: int = ACCUMULATOR
    y: int = Y_VALUE
    mode: int = 0
    m1: int = 0
    memory_word: int = 0
    expect_a: int = ACCUMULATOR
    expect_y: int = Y_VALUE
    expect_r: int = 0
    expect_m1: int = 0
    expect_m2: int = M2_SENTINEL
    expect_k: int | None = None
    expect_m14: int = 0
    expect_request: bool = False
    expect_trap: bool = False
    expect_halt: bool = False


def _short(opcode: int, address: int, register: int = 0) -> int:
    return ((opcode & 0x3F) << 12) | (address & 0xFFF) | ((register & 0xF) << 20)


def _long(opcode: int, address: int, register: int = 0) -> int:
    return ((opcode & 0xF) << 15) | (1 << 19) | ((register & 0xF) << 20) | (address & 0x7FFF)


CASES = {
    # utm writes the effective address, not the raw field: 2 + M1(0x1111).
    "utm": _Case("utm", _long(5, 2, 1), 2, m1=0x1111,
                 expect_m1=0x1113),
    # ati writes A[14:0] into M[eff & 0xF]; register 0 is M0 and stays unwired.
    "ati": _Case("ati", _short(32, 2), 2, expect_m1=0,
                 expect_m2=0x1ABC),
    # xta loads A from memory and forces R_LOG.
    "xta": _Case("xta", _short(8, 2), 2, memory_word=0x1234,
                 expect_a=0x1234, expect_r=0x04),
    # ita loads A from M[eff & 0xF] and forces R_LOG.
    "ita": _Case("ita", _short(34, 2), 2,
                 expect_a=0x2222, expect_r=0x04),
    # utc/uj take the effective address; K must become the target.
    "utc": _Case("utc", _long(2, 2), 2, mode=0x04, expect_r=0x04, expect_k=2),
    "uj": _Case("uj", _long(8, 2), 2, mode=0x04, expect_r=0x04, expect_k=2),
    # uza/u1a copy A to Y and hold A; the branch verdict uses logical R.
    "uza": _Case("uza", _long(6, 2), 2, accumulator=0,
                 mode=0x04, expect_a=0, expect_y=0, expect_r=0x04,
                 expect_k=2),
    "u1a": _Case("u1a", _long(7, 2), 2, mode=0x04,
                 expect_a=ACCUMULATOR, expect_y=ACCUMULATOR,
                 expect_r=0x04, expect_k=2),
    # vlm increments a nonzero M[reg] and branches; M1 must become 0x1112.
    "vlm": _Case("vlm", _long(15, 2, 1), 2, m1=0x1111,
                 expect_m1=0x1112),
    # stop is a gate halt, not a host exception.
    "stop": _Case("stop", _long(11, 2), 2, expect_halt=True),
    # asn shifts through the explicit NAND barrel network.
    "asn": _Case("asn", _short(30, 2), 2, expect_a=0,
                 expect_y=0x159E26AF0000, expect_r=0x04),
    # ntr loads R from the address field.
    "ntr": _Case("ntr", _short(31, 2), 2, expect_r=0x02),
    # Guest extracodes form M14 and enter their supervisor vector.  The gate
    # CPU does not execute the handler, but it must not call it a generic trap.
    "*50": _Case("*50", _short(40, 2), 2, expect_m14=2,
                    expect_k=0x168, expect_request=True),
    "*20": _Case("*20", _long(0, 2), 2, expect_m14=2,
                    expect_k=0x170, expect_request=True),
    # Privileged command in mathematical mode is an explicit gate trap.
    "mod": _Case("mod", _short(2, 2), 2, expect_trap=True),
}

# All arithmetic/exponent command boundaries share one seeded operand word.
# A/Y expectations are the independent floating-point oracle results for
# A=0x123456789ABC, X=0x0F0F0F0F0F0F, Y=0xAAAAAAAAAAAA and R=0; R expectations
# verify that write_r and the mode network are actually selected by the opcode.
_ARITH_OPERAND = 0x0F0F0F0F0F0F
_ARITH_EXPECTATIONS = {
    "a+x": (0x0903478BCFF8, 0x000000000000, 0x10),
    "a-x": (0x10E12569ADF0, 0x8000000000, 0x10),
    "x-a": (0x111EDA96520F, 0x8000000000, 0x10),
    "amx": (0x0903478BCFF8, 0x000000000000, 0x10),
    "arx": (0x21436587A9CB, 0x000000000000, 0x08),
    "avx": (0x0F2EA61D9510, 0x000000000000, 0x10),
    "apx": (0x2468AC000000, 0x000000000000, 0x04),
    "aux": (0x010203040506, 0x000000000000, 0x04),
    "acx": (0x0F0F0F0F0F25, 0x000000000000, 0x04),
    "anx": (0x0F0F0F0F0F13, 0x23456789ABC0, 0x04),
    "e+x": (0x1CD159E26AF0, 0x000000000000, 0x00),
    "e-x": (0x0D159E26AF0, 0x000000000000, 0x00),
    "asx": (0x000000000000, 0x68ACF1357800, 0x04),
    "e+n": (0x12D159E26AF0, 0x000000000000, 0x00),
    "e-n": (0x0AD159E26AF0, 0x000000000000, 0x00),
    "a*x": (0x000000000000, 0xAA0000000000, 0x08),
    "a/x": (0x8121907F6E60, 0x000000000000, 0x08),
}
_ARITH_OPCODES = {name: all_opcodes().index(name)
                  for name in _ARITH_EXPECTATIONS}
CASES.update({
    name: _Case(
        name,
        _short(_ARITH_OPCODES[name], 2),
        2,
        memory_word=_ARITH_OPERAND,
        expect_a=expected_a,
        expect_y=expected_y,
        expect_r=expected_r,
    )
    for name, (expected_a, expected_y, expected_r)
    in _ARITH_EXPECTATIONS.items()
})


def _seed(spec, indices, case: _Case):
    levels = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}
    state = [levels[record["initial"]] for record in spec.dff]

    def set_word(prefix, value, width):
        for bit in range(width):
            state[indices[f"{prefix}{bit}"]] = (
                Logic.ONE if (value >> bit) & 1 else Logic.ZERO)

    opcode = all_opcodes().index(case.name)
    for bit in range(24):
        state[indices[f"fd_w{bit}"]] = (
            Logic.ONE if (case.half >> bit) & 1 else Logic.ZERO)
        state[indices[f"hw{bit}"]] = (
            Logic.ONE if (case.half >> bit) & 1 else Logic.ZERO)
    for bit in range(7):
        state[indices[f"fd_op{bit}"]] = (
            Logic.ONE if (opcode >> bit) & 1 else Logic.ZERO)
    for bit in range(15):
        state[indices[f"gate_mem_addr{bit}"]] = (
            Logic.ONE if (case.address >> bit) & 1 else Logic.ZERO)
        state[indices[f"fd_ea{bit}"]] = (
            Logic.ONE if (case.address >> bit) & 1 else Logic.ZERO)
        state[indices[f"arch_ea{bit}"]] = (
            Logic.ONE if (case.address >> bit) & 1 else Logic.ZERO)
    operand_word = case.address & 0x7
    for word in range(8):
        value = (case.memory_word if word == operand_word
                 else (0xA5A5A5A5A5A5 ^ (word * 0x000100010001))
                 & ((1 << 50) - 1))
        set_word(f"mem_word{word}b", value, 50)
    for bit in range(3):
        state[indices[f"mem_phys{bit}"]] = (
            Logic.ONE if (operand_word >> bit) & 1 else Logic.ZERO)
    set_word("arch_a", case.accumulator, 48)
    set_word("arch_y", case.y, 48)
    set_word("arch_r", case.mode, 6)
    set_word("arch_m1b", case.m1, 15)
    set_word("arch_m2b", M2_SENTINEL, 15)
    return tuple(state)


def _word(state, indices, name, width):
    return sum((1 << bit) for bit in range(width)
               if state[indices[f"{name}{bit}"]] == Logic.ONE)


def _inputs(step, spec):
    inputs = COMP.composite_inputs(step, spec)
    inputs["us_io.operand_ready"] = Logic.ONE
    inputs["mem_io.load_rz"] = Logic.ZERO
    for page in range(32):
        inputs[f"mem_io.rz{page}"] = Logic.ZERO
    for load in ("load_a", "load_y", "load_r", "load_c", "load_applyc", "load_m"):
        inputs[f"arch_io.{load}"] = Logic.ZERO
    inputs["root.clear"] = Logic.ZERO
    return inputs


class GateExtendedCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not installed")
        build = subprocess.run(
            [cls.dotnet, "build", str(SIM / "tools" / "GateSimCSharp"),
             "-c", "Release", "--nologo"],
            capture_output=True, text=True, timeout=300)
        if build.returncode != 0:
            raise unittest.SkipTest(f"GateSimCSharp build failed: {build.stderr[-1000:]}")
        cls.temp = tempfile.TemporaryDirectory()
        cls.netlist_dir = Path(cls.temp.name) / "composite"
        cls.spec = COMP.build_composite_slice()
        EGM.export_slice(cls.spec, cls.netlist_dir)
        cls.indices = {record["name"]: index
                       for index, record in enumerate(cls.spec.dff)}

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def _python_trace(self, case: _Case):
        state = _seed(self.spec, self.indices, case)
        trace = []
        for step in range(STEPS):
            state = COMP.composite_reference(
                self.spec, _inputs(step, self.spec), state)
            trace.append(CIN.state_hash(state))
        return state, trace

    def _run_case(self, case: _Case):
        state, trace = self._python_trace(case)
        self.assertEqual(_word(state, self.indices, "arch_a", 48), case.expect_a)
        self.assertEqual(_word(state, self.indices, "arch_y", 48), case.expect_y)
        self.assertEqual(_word(state, self.indices, "arch_r", 6), case.expect_r)
        self.assertEqual(_word(state, self.indices, "arch_m1b", 15), case.expect_m1)
        self.assertEqual(_word(state, self.indices, "arch_m2b", 15), case.expect_m2)
        self.assertEqual(_word(state, self.indices, "arch_m14b", 15),
                         case.expect_m14)
        self.assertEqual(state[self.indices["gate_extracode_request"]],
                         Logic.ONE if case.expect_request else Logic.ZERO)
        self.assertEqual(state[self.indices["gate_trap"]],
                         Logic.ONE if case.expect_trap else Logic.ZERO)
        self.assertEqual(state[self.indices["gate_halted"]],
                         Logic.ONE if case.expect_halt else Logic.ZERO)

        run = subprocess.run(
            [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
             "-c", "Release", "--no-build", "--",
             "--machine-dir", str(self.netlist_dir),
             "--machine-steps", str(STEPS),
             "--machine-command", case.name,
             "--machine-address", str(case.address), "--machine-trace"],
            capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        command = report["command"]
        self.assertEqual(command["name"], case.name)
        self.assertEqual(command["half"], case.half)
        self.assertEqual(command["archA"], case.expect_a)
        self.assertEqual(command["archY"], case.expect_y)
        self.assertEqual(command["archR"], case.expect_r)
        self.assertEqual(command["archM1"], case.expect_m1)
        self.assertEqual(command["archM2"], case.expect_m2)
        self.assertEqual(command["archM14"], case.expect_m14)
        self.assertEqual(command["extracodeRequest"],
                         "One" if case.expect_request else "Zero")
        self.assertEqual(command["gateTrap"], "One" if case.expect_trap else "Zero")
        self.assertEqual(command["gateHalted"], "One" if case.expect_halt else "Zero")
        if case.expect_k is not None:
            self.assertEqual(command["k"], case.expect_k)
        self.assertEqual(report["stateTrace"], list(trace))
        self.assertEqual(report["stateSha256"], trace[-1])
        self.assertEqual(report["guestExecution"], "none")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timingStatus"], "unknown")

    def test_utm_writes_effective_address(self):
        self._run_case(CASES["utm"])

    def test_ati_writes_accumulator_low_bits_to_m(self):
        self._run_case(CASES["ati"])

    def test_ita_reads_m_and_sets_logical_r(self):
        self._run_case(CASES["ita"])

    def test_utc_jumps_to_effective_address(self):
        self._run_case(CASES["utc"])

    def test_xta_loads_accumulator_from_memory(self):
        self._run_case(CASES["xta"])

    def test_uj_jumps_to_effective_address(self):
        self._run_case(CASES["uj"])

    def test_uza_copies_a_to_y_and_holds_a(self):
        self._run_case(CASES["uza"])

    def test_u1a_copies_a_to_y_and_holds_a(self):
        self._run_case(CASES["u1a"])

    def test_vlm_increments_m_and_branches(self):
        self._run_case(CASES["vlm"])

    def test_stop_asserts_gate_halt(self):
        self._run_case(CASES["stop"])

    def test_asn_shifts_through_nand_barrel_network(self):
        self._run_case(CASES["asn"])

    def test_ntr_loads_r_from_address(self):
        self._run_case(CASES["ntr"])

    def test_additive_arithmetic_commands_match_gate_oracle(self):
        for name in ("a+x", "a-x", "x-a", "amx", "avx"):
            with self.subTest(name=name):
                self._run_case(CASES[name])

    def test_bitwise_arithmetic_commands_match_gate_oracle(self):
        for name in ("arx", "apx", "aux", "acx", "anx"):
            with self.subTest(name=name):
                self._run_case(CASES[name])

    def test_exponent_and_shift_commands_match_gate_oracle(self):
        for name in ("e+x", "e-x", "asx", "e+n", "e-n"):
            with self.subTest(name=name):
                self._run_case(CASES[name])

    def test_multiplicative_commands_match_gate_oracle(self):
        for name in ("a*x", "a/x"):
            with self.subTest(name=name):
                self._run_case(CASES[name])

    def test_extracode_forms_m14_and_vector(self):
        for name in ("*50", "*20"):
            with self.subTest(name=name):
                self._run_case(CASES[name])

    def test_privileged_command_traps_in_mathematical_mode(self):
        self._run_case(CASES["mod"])


if __name__ == "__main__":
    unittest.main()
