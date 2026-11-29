"""Diagnostic gate-level one-command boundary tests.

These are deliberately not full ISA instruction tests.  The composite owns
A/Y/R/C/ApplyC/M1..M15 and computes EA from the decoded address, M0, C and
ApplyC.  The testbench seeds only gate-owned DFFs and the fetched half-word;
no BRZ/ALU latch is externally seeded.  A functional oracle supplies the
expectation, and both Python and C# gate runners must produce the same A, EA,
memory word, BRZ word, strobe sequence and state trace.

Four explicit commands are covered: ``atx`` writes A to memory[2], and
``aax``/``aex``/``aox`` perform AND/XOR/OR with memory[2] under the R_LOG
mode/Y rules.  No ISA executor is called
from inside the gate path.  The C# report remains ``guestExecution="none"``,
``verified=false`` and ``hardwareOsBootProven=false``.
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

    def __init__(self, accumulator: int, y: int, mode: int):
        self.a = accumulator
        self.y = y
        self.mode = mode
        self.m = [0] * 16
        self.pc = 0
        self.half = 0


@dataclass(frozen=True)
class _Case:
    name: str
    half: int
    address: int
    accumulator: int
    y: int
    mode: int
    memory_word: int
    expected_a: int
    expected_y: int
    expected_mode: int
    expected_memory: int
    trace: tuple[str, ...]


class GateOneCommandTests(unittest.TestCase):
    address = 2
    accumulator = 0x123456789ABC
    # BRZ writeback needs five half-steps: the retiring strobe DFF itself is
    # captured one edge after the memory write is visible.
    steps = 5

    cases = {
        "atx": _Case(
            name="atx", half=2, address=2,
            accumulator=0x123456789ABC, y=0, mode=0, memory_word=0,
            expected_a=0x123456789ABC, expected_y=0, expected_mode=0,
            expected_memory=0x123456789ABC,
            trace=(
                "a83461c6e0103579ceec6009038b31fe426124f3d2a4cbb7328c406369e8f2b9",
                "25655f3d1965401029300be268ef486bafb7edf7fa2bab288654f509aff7f653",
                "9b865bb291e0297352f2e173391e653a737d070573810dd8f790551cc808f8d7",
                "405c982ff4abce9cf80ca5a3d1bb5295e12488c4c48306209fe73dd9804c7380",
                "acd94d5504b33ca1e11c20509731dd3712b5c833005748eb3ad1cbba9b3641b1",
            ),
        ),
        "aax": _Case(
            name="aax", half=(9 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "9fc9e3a6c4c6f63a7e7b9ed30fac7ea9a7bd3cb59dacf85d1d22c2fc27c126e2",
                "40aff066d0eb02332d74a8bd7432935ba951850e70168b611e320d9024bb385f",
                "4cd83a46fe639f4a5cf21f35c07a8b5253ce9a1947e4372d06161907f0f62359",
                "0f78b57d47bc643ffdc7c3312b41bdcc9de84d2754ef65cc6af72def868c916b",
                "e9df0286e84c2be262bdb5f7fc8357dd39fbc785c5c565ea5f67ec1a5c18fb6c",
            ),
        ),
        "aex": _Case(
            name="aex", half=(10 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1D3B597795B3, expected_y=0x123456789ABC,
            expected_mode=0x04, expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "6801a2f2eff2b76d3493ff1379d82423ab116cdd738b83d19579052861ea97f8",
                "ded4ba34851bf84eece7fb95c231c6fe9c957028773ecc2c39f1394587ba6a1b",
                "92e9dd7d7172100fcb6ddda929d8fb6768621bdce69922cd83e03f10a4410af2",
                "2951835d0ef5821472c4f78dbf07deb878d7b2c50e288a6a227afebd36c971e2",
                "12a9adb4f0ba01219b156b8ce0342f1f71c30bdc0bf9c76a4d6ed87a82c46822",
            ),
        ),
        "aox": _Case(
            name="aox", half=(13 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "858dc7fe77c2412317c01ee6a95b938d3d510423093965e1c79bbf146f0ecedf",
                "e02a1102b51be3e0542416f360dedaca1340887cdfab8824fd8e4aca8b3dc730",
                "87dcb6b55b1a89c0f54da0d71699c8fcde75630da66ba765bc5a7d7d91ea647f",
                "8428e563981c4f3cb370c94389789136b22484d0feddb0e079d9d8becc46e0b8",
                "2d2d63766e3c16485523afdee6e784e9fb42893428cd81daa40c97170df8c89e",
            ),
        ),
    }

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

    def _seed(self, spec, indices, case: _Case):
        levels = self._levels()
        state = [levels[record["initial"]] for record in spec.dff]

        def set_word(prefix, value, width):
            for bit in range(width):
                state[indices[f"{prefix}{bit}"]] = (
                    Logic.ONE if (value >> bit) & 1 else Logic.ZERO)

        for bit in range(24):
            state[indices[f"fd_w{bit}"]] = (
                Logic.ONE if (case.half >> bit) & 1 else Logic.ZERO)
            state[indices[f"hw{bit}"]] = (
                Logic.ONE if (case.half >> bit) & 1 else Logic.ZERO)
        set_word("fd_ea", case.address, 15)
        set_word("mem_dout", case.half if case.name == "atx" else 0, 50)
        set_word("mem_word2b", case.memory_word, 50)
        set_word("arch_a", case.accumulator, 48)
        set_word("arch_y", case.y, 48)
        set_word("arch_r", case.mode, 6)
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

    def _oracle(self, case: _Case):
        """Functional boundary expectation; never called by the gate runner."""
        self.assertEqual(bt.decode_half(case.half)[0], case.name)
        state = _OracleState(case.accumulator, case.y, case.mode)
        memory = [0] * 16
        memory[case.address] = case.memory_word

        def read(address):
            return memory[address & 0x7FFF]

        def write(address, word):
            memory[address & 0x7FFF] = word & 0xFFFFFFFFFFFF

        result = besm6_core.execute_half(state, case.half, read, write, None)
        self.assertIsNone(result.jump)
        self.assertFalse(result.halted)
        self.assertFalse(result.overflow)
        self.assertEqual(state.a, case.expected_a)
        self.assertEqual(state.y, case.expected_y)
        self.assertEqual(state.mode, case.expected_mode)
        self.assertEqual(state.m, [0] * 16)
        self.assertEqual(memory[case.address], case.expected_memory)
        return memory

    def _run_case(self, case: _Case):
        expected_memory = self._oracle(case)
        spec = COMP.build_composite_slice()
        indices = {record["name"]: index
                   for index, record in enumerate(spec.dff)}
        state = self._seed(spec, indices, case)
        trace = []
        for step in range(self.steps):
            state = COMP.composite_reference(
                spec, self._inputs(step, spec), state)
            trace.append(CIN.state_hash(state))

        self.assertEqual(tuple(trace), case.trace)
        self.assertEqual(trace[-1], case.trace[-1])
        self.assertEqual(
            self._word(state, indices, "arch_a", 48), case.expected_a)
        self.assertEqual(
            self._word(state, indices, "arch_y", 48), case.expected_y)
        self.assertEqual(
            self._word(state, indices, "arch_r", 6), case.expected_mode)
        self.assertEqual(
            self._word(state, indices, "arch_ea", 15), case.address)
        self.assertEqual(
            self._word(state, indices, "mem_word2b", 50),
            expected_memory[case.address],
        )
        self.assertEqual(
            self._word(state, indices, "rf_brz0b", 50), case.accumulator)
        self.assertEqual(state[indices["us_retire"]], Logic.ZERO)
        self.assertEqual(state[indices["us_hold"]], Logic.ZERO)
        self.assertEqual(state[indices["us_stage0"]], Logic.ONE)
        self.assertEqual(state[indices["us_stage1"]], Logic.ZERO)

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / f"{case.name}-composite")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            run = subprocess.run(
                [self.dotnet, "run", "--project",
                 str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(self.steps),
                 "--machine-command", case.name, "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        command = report["command"]
        self.assertEqual(command["name"], case.name)
        self.assertEqual(command["half"], case.half)
        self.assertEqual(command["accumulator"], f"0x{case.accumulator:X}")
        self.assertEqual(command["memoryWord2Seed"], case.memory_word)
        self.assertEqual(command["archA"], case.expected_a)
        self.assertEqual(command["archY"], case.expected_y)
        self.assertEqual(command["archR"], case.expected_mode)
        self.assertEqual(command["aluResult"], case.expected_a)
        self.assertEqual(command["decodedValid"], "One")
        self.assertEqual(command["ea"], case.address)
        self.assertEqual(command["memoryWord2"], case.expected_memory)
        self.assertEqual(command["brz0"], case.accumulator)
        self.assertEqual(command["stage"], {"bit0": "One", "bit1": "Zero"})
        self.assertEqual(command["strobes"], {
            "rpk": "One", "pvr": "One", "spop": "Zero",
            "izop": "Zero", "retire": "Zero", "hold": "Zero",
        })
        self.assertEqual(report["stateTrace"], list(case.trace))
        self.assertEqual(report["stateSha256"], case.trace[-1])
        self.assertEqual(report["steps"], self.steps)
        self.assertEqual(report["machine"]["kind"], "composite")
        self.assertEqual(report["machine"]["frontBlocks"], 10)
        self.assertEqual(
            report["machine"]["binarySha256"],
            manifest["format"]["binary_sha256"],
        )
        self.assertEqual(report["guestExecution"], "none")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timingStatus"], "unknown")

    def test_atx_writes_accumulator_to_memory_in_python_and_csharp(self):
        self._run_case(self.cases["atx"])

    def test_aax_and_accumulator_with_memory_in_python_and_csharp(self):
        self._run_case(self.cases["aax"])

    def test_aex_xor_accumulator_with_memory_in_python_and_csharp(self):
        self._run_case(self.cases["aex"])

    def test_aox_or_accumulator_with_memory_in_python_and_csharp(self):
        self._run_case(self.cases["aox"])


if __name__ == "__main__":
    unittest.main()
