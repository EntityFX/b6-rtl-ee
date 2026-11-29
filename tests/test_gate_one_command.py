"""Diagnostic gate-level `atx` boundary test.

This is deliberately not a full ISA instruction test.  The composite now has a
gate owner for A/Y/R/C/ApplyC/M1..M15 and computes EA from the decoded address,
M0, C and ApplyC.  The testbench seeds only the gate-owned A register and the
fetched half-word; no BRZ/ALU latch is externally seeded.  A functional oracle
writes A to memory[2], and both Python and C# gate runners must produce the
same A, EA, memory word, BRZ word, strobe sequence and state trace.

No ISA executor is called from inside the gate path.  The C# report remains
``guestExecution="none"``, ``verified=false`` and ``hardwareOsBootProven=false``.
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

import besm6_core  # noqa: E402
import besm6tape as bt  # noqa: E402
import cpu_internal_netlist as CIN  # noqa: E402
import export_gate_machine as EGM  # noqa: E402
import gate_composite as COMP  # noqa: E402
from netlist import Logic  # noqa: E402


class _OracleState:
    """Minimal mutable state for besm6_core.execute_half."""

    __slots__ = ("a", "y", "mode", "m", "pc", "half")

    def __init__(self, accumulator: int):
        self.a = accumulator
        self.y = 0
        self.mode = 0
        self.m = [0] * 16
        self.pc = 0
        self.half = 0


class GateOneCommandTests(unittest.TestCase):
    address = 2
    accumulator = 0x123456789ABC
    half = address  # `atx 2`, short opcode 0, address 2, register 0
    # BRZ writeback needs five half-steps: the retiring strobe DFF itself is
    # captured one edge after the memory write is visible.
    steps = 5

    #: C# --machine-command atx trace, also asserted against the Python runner.
    expected_trace = (
        "e5ae4be6ed3c05e4fe45198f5de6f8a8d9a583dda30b98fd693d625ef6d9cb5d",
        "480ccc058257224210ab21c6122d4f90f811fbde204c7a71d6633034f72fc989",
        "a0be17955e082ebcdac98037baa43a6a9f40a57ecbf35405104a1c8799799d4c",
        "3b45eaad2f402fde2cf2c34dbdb92ab6f52746b2ad56d2996eb90ec2185ce2b3",
        "2c9eb9667d003dfff4c871747e69c89f8199c925712d02e7bcfe248e08c07416",
    )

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
    def _levels():
        return {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}

    def _seed(self, spec, indices):
        levels = self._levels()
        state = [levels[record["initial"]] for record in spec.dff]

        def set_word(prefix, value, width):
            for bit in range(width):
                state[indices[f"{prefix}{bit}"]] = (
                    Logic.ONE if (value >> bit) & 1 else Logic.ZERO)

        for bit in range(24):
            state[indices[f"fd_w{bit}"]] = (
                Logic.ONE if (self.half >> bit) & 1 else Logic.ZERO)
            state[indices[f"hw{bit}"]] = (
                Logic.ONE if (self.half >> bit) & 1 else Logic.ZERO)
        set_word("fd_ea", self.address, 15)
        set_word("mem_dout", self.half, 50)
        set_word("mem_word2b", 0, 50)
        set_word("arch_a", self.accumulator, 48)
        return tuple(state)

    @staticmethod
    def _inputs(step, spec):
        """Replace only synthetic ports that would stall/fault this boundary."""
        inputs = COMP.composite_inputs(step, spec)
        inputs["us_io.operand_ready"] = Logic.ONE
        inputs["guest_io.valid"] = Logic.ZERO
        inputs["guest_io.ready"] = Logic.ZERO
        inputs["guest_io.install"] = Logic.ZERO
        inputs["mem_io.load_rz"] = Logic.ZERO
        for page in range(32):
            inputs[f"mem_io.rz{page}"] = Logic.ZERO
        for load in ("load_a", "load_y", "load_r", "load_c", "load_applyc",
                     "load_m"):
            inputs[f"arch_io.{load}"] = Logic.ZERO
        inputs["root.clear"] = Logic.ZERO
        return inputs

    @staticmethod
    def _word(state, indices, name, width):
        value = 0
        for bit in range(width):
            if state[indices[f"{name}{bit}"]] == Logic.ONE:
                value |= 1 << bit
        return value

    def _oracle(self):
        """Functional boundary expectation; never called by the gate runner."""
        self.assertEqual(bt.decode_half(self.half)[0], "atx")
        state = _OracleState(self.accumulator)
        memory = [0] * 16

        def read(address):
            return memory[address & 0x7FFF]

        def write(address, word):
            memory[address & 0x7FFF] = word & 0xFFFFFFFFFFFF

        result = besm6_core.execute_half(state, self.half, read, write, None)
        self.assertIsNone(result.jump)
        self.assertFalse(result.halted)
        self.assertFalse(result.overflow)
        self.assertEqual(state.a, self.accumulator)
        self.assertEqual(state.y, 0)
        self.assertEqual(state.mode, 0)
        self.assertEqual(state.m, [0] * 16)
        self.assertEqual(memory[self.address], self.accumulator)
        return memory

    def test_atx_writes_accumulator_to_memory_in_python_and_csharp(self):
        expected_memory = self._oracle()
        spec = COMP.build_composite_slice()
        indices = {record["name"]: index
                   for index, record in enumerate(spec.dff)}
        state = self._seed(spec, indices)
        trace = []
        for step in range(self.steps):
            state = COMP.composite_reference(
                spec, self._inputs(step, spec), state)
            trace.append(CIN.state_hash(state))

        self.assertEqual(tuple(trace), self.expected_trace)
        self.assertEqual(trace[-1], self.expected_trace[-1])
        self.assertEqual(
            self._word(state, indices, "arch_a", 48), self.accumulator)
        self.assertEqual(
            self._word(state, indices, "arch_ea", 15), self.address)
        self.assertEqual(
            self._word(state, indices, "mem_word2b", 50),
            expected_memory[self.address],
        )
        self.assertEqual(
            self._word(state, indices, "rf_brz0b", 50), self.accumulator)
        self.assertEqual(state[indices["us_retire"]], Logic.ZERO)
        self.assertEqual(state[indices["us_hold"]], Logic.ZERO)
        self.assertEqual(state[indices["us_stage0"]], Logic.ONE)
        self.assertEqual(state[indices["us_stage1"]], Logic.ZERO)

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / "atx-composite")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            run = subprocess.run(
                [self.dotnet, "run", "--project",
                 str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(self.steps),
                 "--machine-command", "atx", "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        command = report["command"]
        self.assertEqual(command["name"], "atx")
        self.assertEqual(command["half"], self.address)
        self.assertEqual(command["accumulator"], "0x123456789ABC")
        self.assertEqual(command["archA"], self.accumulator)
        self.assertEqual(command["ea"], self.address)
        self.assertEqual(command["memoryWord2"], expected_memory[self.address])
        self.assertEqual(command["brz0"], self.accumulator)
        self.assertEqual(command["stage"], {"bit0": "One", "bit1": "Zero"})
        self.assertEqual(command["strobes"], {
            "rpk": "One", "pvr": "One", "spop": "Zero",
            "izop": "Zero", "retire": "Zero", "hold": "Zero",
        })
        self.assertEqual(report["stateTrace"], list(self.expected_trace))
        self.assertEqual(report["stateSha256"], self.expected_trace[-1])
        self.assertEqual(report["steps"], self.steps)
        self.assertEqual(report["machine"]["kind"], "composite")
        self.assertEqual(report["machine"]["frontBlocks"], 8)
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
