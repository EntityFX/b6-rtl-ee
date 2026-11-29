"""Diagnostic gate-level vtm index-writeback tests.

``vtm`` is the first long opcode admitted to the composite gate machine.  Its
architecture-level contract is ``M[reg] = addr`` (the raw 15-bit address field,
not the effective address), with M0 still wired to zero.  This test module
seeds only gate-owned DFFs and the fetched half-word, compares the functional
oracle from ``besm6_core.execute_half``, and requires the Python and C# gate
runners to produce byte-identical state traces.

No ISA executor is called from inside the gate path.  The C# report stays
``guestExecution="none"``, ``verified=false`` and ``hardwareOsBootProven=false``.
A long instruction must also *not* jump to its address field: ``vtm`` is not a
gate branch opcode, so the branch latch stays clear and K/H advances sequentially.
"""
from __future__ import annotations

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
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM))

import besm6_core  # noqa: E402
import besm6tape as bt  # noqa: E402
import cpu_internal_netlist as CIN  # noqa: E402
from decoder import all_opcodes  # noqa: E402
import export_gate_machine as EGM  # noqa: E402
import gate_composite as COMP  # noqa: E402
from netlist import Logic, bus_inputs  # noqa: E402
import tests.test_gate_one_command as _one_command  # noqa: E402


ADDRESS = 5
REGISTER = 1
HALF = ADDRESS | (4 << 15) | (1 << 19) | (1 << 20)
STEPS = 7
ACCUMULATOR = 0x123456789ABC
Y_VALUE = 0xAAAAAAAAAAAA
M2_SENTINEL = 0x2222
TRACE = (
    "ae95a0ed2c9525c1bfd0f814860c0e17fc2662713ecfa1549fba0caabaa773cc",
    "978898ecaf12982f70ba18291dfc86264d0599c7da488a0b91ca79930b56258f",
    "b4a71559f392daeba0c38e05467c5bf1414379f54e695f7518ea25c483873e40",
    "464c9058dd134812e5cd57f880582f730c50ed89f731375307f335bd27d8ddb3",
    "a5a34b7b65ce9cf246bf436b42d102956b578750bede87b8cacd4fd33fb0a3df",
    "ce437b707b205db9c6d11d656bf4f027369c521f8a54d46bd65b11b0bdea29ca",
    "3701dcf94b073c0832c93b6ee26d0539293adc4a2b46b37e86acab63b449c090",
)


class _OracleState:
    """Minimal mutable state accepted by ``besm6_core.execute_half``."""

    __slots__ = ("a", "y", "mode", "m", "pc", "half")

    def __init__(self, m1=0):
        self.a = ACCUMULATOR
        self.y = Y_VALUE
        self.mode = 0
        self.m = [0] * 16
        self.m[REGISTER] = m1
        self.m[2] = M2_SENTINEL
        self.pc = 0
        self.half = 0


class GateVtmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not installed")
        project = SIM / "tools" / "GateSimCSharp"
        build = subprocess.run(
            [cls.dotnet, "build", str(project), "-c", "Release", "--nologo"],
            capture_output=True, text=True, timeout=300,
        )
        if build.returncode != 0:
            raise unittest.SkipTest(f"GateSimCSharp build failed: {build.stderr[-1000:]}")

    @staticmethod
    def _seed(spec, indices, m1=0):
        """Seed gate-owned DFFs exactly as the C# command driver does."""
        levels = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}
        state = [levels[record["initial"]] for record in spec.dff]

        def set_word(prefix, value, width):
            for bit in range(width):
                state[indices[f"{prefix}{bit}"]] = (
                    Logic.ONE if (value >> bit) & 1 else Logic.ZERO)

        opcode = all_opcodes().index("vtm")
        for bit in range(24):
            state[indices[f"fd_w{bit}"]] = (
                Logic.ONE if (HALF >> bit) & 1 else Logic.ZERO)
            state[indices[f"hw{bit}"]] = (
                Logic.ONE if (HALF >> bit) & 1 else Logic.ZERO)
        for bit in range(7):
            state[indices[f"fd_op{bit}"]] = (
                Logic.ONE if (opcode >> bit) & 1 else Logic.ZERO)
        for bit in range(15):
            state[indices[f"gate_mem_addr{bit}"]] = (
                Logic.ONE if (ADDRESS >> bit) & 1 else Logic.ZERO)
        set_word("fd_ea", ADDRESS, 15)
        set_word("arch_ea", ADDRESS, 15)
        set_word("mem_dout", 0, 50)
        operand_word = ADDRESS & 0x7
        for word in range(8):
            value = (0 if word == operand_word
                     else (0xA5A5A5A5A5A5 ^ (word * 0x000100010001))
                     & ((1 << 50) - 1))
            set_word(f"mem_word{word}b", value, 50)
        for bit in range(3):
            state[indices[f"mem_phys{bit}"]] = (
                Logic.ONE if (operand_word >> bit) & 1 else Logic.ZERO)
        set_word("arch_a", ACCUMULATOR, 48)
        set_word("arch_y", Y_VALUE, 48)
        set_word("arch_r", 0, 6)
        set_word("arch_m1b", m1, 15)
        set_word("arch_m2b", M2_SENTINEL, 15)
        return tuple(state)

    @staticmethod
    def _word(state, indices, name, width):
        value = 0
        for bit in range(width):
            if state[indices[f"{name}{bit}"]] == Logic.ONE:
                value |= 1 << bit
        return value

    def _oracle(self, m1=0):
        """Functional expectation; never called by the gate runner."""
        self.assertEqual(bt.decode_half(HALF),
                         ("vtm", ADDRESS, REGISTER, 1))
        state = _OracleState(m1)
        writes = []

        def read(address):
            return 0

        def write(address, word):
            writes.append((address, word))

        result = besm6_core.execute_half(state, HALF, read, write, None)
        self.assertIsNone(result.jump)
        self.assertFalse(result.halted)
        self.assertFalse(result.overflow)
        self.assertEqual(writes, [])
        self.assertEqual(state.a, ACCUMULATOR)
        self.assertEqual(state.y, Y_VALUE)
        self.assertEqual(state.mode, 0)
        self.assertEqual(state.m[0], 0)
        self.assertEqual(state.m[REGISTER], ADDRESS)
        self.assertEqual(state.m[2], M2_SENTINEL)
        return state.m

    def _run_python(self, m1=0):
        spec = COMP.build_composite_slice()
        indices = {record["name"]: index
                   for index, record in enumerate(spec.dff)}
        state = self._seed(spec, indices, m1)
        trace = []
        for step in range(STEPS):
            state = COMP.composite_reference(
                spec, _one_command.GateOneCommandTests._inputs(step, spec), state)
            trace.append(CIN.state_hash(state))
        return spec, indices, state, tuple(trace)

    def test_vtm_writes_raw_address_and_holds_other_gate_state(self):
        expected_m = self._oracle()
        spec, indices, state, trace = self._run_python()
        self.assertNotIn("arch_m0b0", indices)
        self.assertEqual(trace, TRACE)
        self.assertEqual(self._word(state, indices, "arch_m1b", 15), ADDRESS)
        self.assertEqual(self._word(state, indices, "arch_m2b", 15), M2_SENTINEL)
        self.assertEqual(self._word(state, indices, "arch_a", 48), ACCUMULATOR)
        self.assertEqual(self._word(state, indices, "arch_y", 48), Y_VALUE)
        self.assertEqual(self._word(state, indices, "arch_r", 6), 0)
        # vtm is not in the gate branch subset, so a long vtm must advance K
        # sequentially instead of jumping to its address field.
        self.assertEqual(self._word(state, indices, "fd_k", 15), 1)
        self.assertEqual(state[indices["fd_h"]], Logic.ZERO)
        self.assertEqual(state[indices["us_retire"]], Logic.ZERO)
        self.assertEqual(state[indices["us_hold"]], Logic.ZERO)
        self.assertEqual(self._word(state, indices, "mem_word5b", 50), 0)
        self.assertEqual(spec.front_blocks, 18)
        self.assertEqual(spec.early_blocks, 13)

    def test_vtm_write_is_address_not_effective_address(self):
        # With a nonzero M1 the effective address would be 0x1116.  The gate
        # M-write path reads the decoded address field, so the raw 5 is stored.
        nonzero_m1 = 0x1111
        expected_m = self._oracle(nonzero_m1)
        _, indices, state, _ = self._run_python(nonzero_m1)
        self.assertEqual(expected_m[REGISTER], ADDRESS)
        self.assertEqual(self._word(state, indices, "arch_m1b", 15), ADDRESS)
        self.assertEqual(self._word(state, indices, "arch_m2b", 15), M2_SENTINEL)

    def test_vtm_opcode_support_is_a_gate_owned_verdict(self):
        names = all_opcodes()
        code = names.index("vtm")
        self.assertEqual(code, 68)
        support = COMP._opcode_support_glue()
        levels = support.evaluate(bus_inputs("op", 7, code))
        self.assertEqual(levels["vtm"], Logic.ONE)
        self.assertEqual(levels["supported"], Logic.ONE)
        self.assertEqual(levels["unsupported"], Logic.ZERO)
        atx = support.evaluate(bus_inputs("op", 7, names.index("atx")))
        self.assertEqual(atx["vtm"], Logic.ZERO)

    def test_vtm_python_and_csharp_gate_traces_match(self):
        self._oracle()
        spec, _, _, trace = self._run_python()
        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(
                spec, Path(directory) / "vtm-composite")
            manifest = json.loads(
                export.manifest.read_text(encoding="utf-8"))
            run = subprocess.run(
                [self.dotnet, "run", "--project",
                 str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(STEPS),
                 "--machine-command", "vtm",
                 "--machine-address", str(ADDRESS), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        command = report["command"]
        self.assertEqual(command["name"], "vtm")
        self.assertEqual(command["half"], HALF)
        self.assertEqual(command["address"], ADDRESS)
        self.assertEqual(command["register"], REGISTER)
        self.assertEqual(command["archM1"], ADDRESS)
        self.assertEqual(command["archM2"], M2_SENTINEL)
        self.assertEqual(command["k"], 1)
        self.assertEqual(command["h"], "Zero")
        self.assertEqual(command["archA"], ACCUMULATOR)
        self.assertEqual(command["archY"], Y_VALUE)
        self.assertEqual(command["archR"], 0)
        self.assertEqual(command["gateTrap"], "Zero")
        self.assertEqual(command["gateHalted"], "Zero")
        self.assertEqual(command["gateBranch"], "Zero")
        # After vtm retires M1=ADDRESS, the next RPK captures the new EA
        # ADDRESS+M1; this is the memory-address latch, not the vtm M write.
        self.assertEqual(command["gateMemAddr"], ADDRESS + ADDRESS)
        self.assertEqual(report["stateTrace"], list(trace))
        self.assertEqual(report["stateSha256"], TRACE[-1])
        self.assertEqual(report["steps"], STEPS)
        self.assertEqual(report["machine"]["kind"], "composite")
        self.assertEqual(report["machine"]["frontBlocks"], 18)
        self.assertEqual(report["machine"]["earlyBlocks"], 13)
        self.assertEqual(
            report["machine"]["binarySha256"],
            manifest["format"]["binary_sha256"],
        )
        self.assertEqual(report["guestExecution"], "none")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timingStatus"], "unknown")


if __name__ == "__main__":
    unittest.main()
