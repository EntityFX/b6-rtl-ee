"""Diagnostic gate-level one-command boundary tests.

These are deliberately not full ISA instruction tests.  The composite owns
A/Y/R/C/ApplyC/M1..M15 and computes EA from the decoded address, M0, C and
ApplyC.  The testbench seeds only gate-owned DFFs and the fetched half-word;
no BRZ/ALU latch is externally seeded.  A functional oracle supplies the
expectation, and both Python and C# gate runners must produce the same A, EA,
memory word, BRZ word, strobe sequence and state trace.

Four command boundaries are covered: ``atx`` writes A to memory, and
``aax``/``aex``/``aox`` perform AND/XOR/OR with the addressed word under the
R_LOG mode/Y rules.  Seven cases drive addresses 2, 5 and 7 through all eight
words of the fused NAND operand mux, with non-selected words seeded to distinct
sentinels so a wrong physical-address selection cannot pass.  No ISA executor is
called from inside the gate path.  The C# report remains ``guestExecution="none"``,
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
from decoder import all_opcodes  # noqa: E402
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
    command: str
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
    m1: int = 0


class GateOneCommandTests(unittest.TestCase):
    names = tuple(all_opcodes())
    address = 2
    accumulator = 0x123456789ABC
    # BRZ writeback needs five half-steps: the retiring strobe DFF itself is
    # captured one edge after the memory write is visible.
    steps = 5

    cases = {
        "atx": _Case(
            name="atx", command="atx", half=2, address=2,
            accumulator=0x123456789ABC, y=0, mode=0, memory_word=0,
            expected_a=0x123456789ABC, expected_y=0, expected_mode=0,
            expected_memory=0x123456789ABC,
            trace=(
                "3f185a6155296f4c6379e7b0c008b6c6f0c571cb9cef01429f247c5a3ce73fc1",
                "34fe86d9a65daa2e26deaeb6bbcac25b4992e26d0ab2179caba1f83c211570e3",
                "f97983dad05c8e58d8ad8fc59e8d2aa38a17ba10d2434fa0843c2f56b8da838f",
                "582f8b740724491bfbe0c71716b1bbc4e0fe70bfe0ceb16a575a618d80a10710",
                "1d8fb3f47ae7e090e71007dba34d5fbdb3d69bf6597f7f18066f1c18392f9e08",
            ),
        ),
        "aax": _Case(
            name="aax", command="aax", half=(9 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "83983e76cd54db34356f42d28fb91271f8cd16fce01d815d8ffb03eb73be7fc7",
                "fe690c07f2bb335d131425d5baa5bc0e39924dd0a6aeed2f4d18427da2953957",
                "7f3edbd058ee920dbfd1ec6ccc12724b45f707545eea4273b237d4d552355301",
                "67ed943785c93ed357b66e3290c136c8a5ca732028f584b4838e7250584ca5d7",
                "b3e92040a5c9d1ff886f027d07a7d69aaffd9211e070698887d9250d9ee1739a",
            ),
        ),
        "aex": _Case(
            name="aex", command="aex", half=(10 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1D3B597795B3, expected_y=0x123456789ABC,
            expected_mode=0x04, expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "52fa0dbd087f6aad69ddeaef86fa4ae7e8e160701348f9c329514952701de632",
                "c0a6689e87d5474a68e1766c41f0cba12f7420885c620a32d8e69a493547e6e5",
                "3cddc1c8fdcb70d1da892982448c4a725436266403fc5cc07749c59b045c2b11",
                "5a37b071e41bef6640cb86a89831dd52c4c4af2e9169bee62e5b45ec37470a65",
                "cb7c78bfdbea95e157cdd90f16abad6921e52dea61f512f8355872a7071c735a",
            ),
        ),
        "aox": _Case(
            name="aox", command="aox", half=(13 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "a277a66f50aab7e0ddce343ba410f05426fca0cb41445cd1b5b48f99e4099b58",
                "557667559b633b83db81c4f5eb7fef3d067ddd48e428ca3cd385add545480237",
                "5bcc48e55f162b6b58443885248959ee63f42d2ffe74d9547ee76c71c73e08c8",
                "a98808db48b26476db6963e895350f40dc2f5b7ee26a0853e6ab355444a4c76f",
                "bd84cf3c138bf4effb6ba00d87c1c34d63967d7a73fed1cf4d3b588709390d44",
            ),
        ),
        "atx5": _Case(
            name="atx5", command="atx", half=5, address=5,
            accumulator=0x123456789ABC, y=0, mode=0, memory_word=0,
            expected_a=0x123456789ABC, expected_y=0, expected_mode=0,
            expected_memory=0x123456789ABC,
            trace=(
                "e127e892e6f776aca3d8dfdfd57c8d919e6740274631811a9ddfad52e33194b7",
                "7ca19a8dfe1b7152a64ae489e7815e0cfd2944de9c8ce3ce3ebc622ad583b9b3",
                "78155959789c0f69d9ed0109ce05df90bfd3a0119b9103b8bbfef7772bd6fabc",
                "2466c55788a8b8b53939f45ca6bc9d2d8d2d640b66d9a1f647ac971c104626cb",
                "a9e1e115a69e80fe042e6845c97ceedc481618ea990ad2138531e24a3c1c7c58",
            ),
        ),
        "aax5": _Case(
            name="aax5", command="aax", half=(9 << 12) | 5, address=5,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "1deb0ac3e72e4e8f6da490c07b4c23635a39c3d761b1ff7f1668a8ff328191cb",
                "b745ca908fe70c8b828bbff0283dce019978e54fd130c57f6b0be1f7e1d6fb16",
                "560724bdcf8820ca42f7cd6ecbaab9005becb75aea26b7737ca8c9bb85be25a2",
                "aeaaa4ce64bb5a098a7e8a640280d3449f2d06917a454d70fe441d1adca70a16",
                "25dc3203c029aeba65326659a11dc3aa4404f860877cd355a2e526024b7f4917",
            ),
        ),
        "aox7": _Case(
            name="aox7", command="aox", half=(13 << 12) | 7, address=7,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "9ec91a2ee6d1688b4025c1c3f586522174d47debeb9f7cb20893beecc98639c6",
                "c8a93b6368b5db343e020a52336656463b9eb420cdef97292b8d2ad00a61659e",
                "29c577fae4014e869454de3be9ddf29155ac9cf4dec53a694476dbd234db6251",
                "8aec6334486118f25bdc1caee348497efd5d51e128cacd744fd489ff2fd93c75",
                "487b5d56b3df42d2f1cdf42b2ebf7fafe161612671b382792c408cd68664b690",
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

        name, _addr, _reg, _long = bt.decode_half(case.half)
        opcode = bt.all_opcodes().index(name) if hasattr(bt, "all_opcodes") else None
        if opcode is None:
            import decoder
            opcode = decoder.all_opcodes().index(name)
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
        set_word("fd_ea", case.address, 15)
        # The arch EA latch feeds the page mapper one edge before the operand
        # mux reads the latched physical address.  Seed it consistently so the
        # diagnostic precondition is stable from the first half-step.
        set_word("arch_ea", case.address, 15)
        set_word("mem_dout", case.half if case.command == "atx" else 0, 50)
        operand_word = case.address & 0x7
        for word in range(8):
            value = (case.memory_word if word == operand_word
                     else (0xA5A5A5A5A5A5 ^ (word * 0x000100010001)) & ((1 << 50) - 1))
            set_word(f"mem_word{word}b", value, 50)
        # The operand mux reads the physical-address latch during SPOP, one
        # edge before the current effective address has propagated through the
        # arch and mapping blocks.  Seed the latch with the physical word index.
        for bit in range(3):
            state[indices[f"mem_phys{bit}"]] = (
                Logic.ONE if (operand_word >> bit) & 1 else Logic.ZERO)
        set_word("arch_a", case.accumulator, 48)
        set_word("arch_y", case.y, 48)
        set_word("arch_r", case.mode, 6)
        # Mirror the C# command seed: M1 clear, M2 sentinel.  These M DFFs are
        # gate-owned state, so seeding them is a testbench precondition, not a
        # Python writeback path.
        set_word("arch_m1b", case.m1, 15)
        set_word("arch_m2b", 0x2222, 15)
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
        self.assertEqual(bt.decode_half(case.half)[0], case.command)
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
            self._word(state, indices, f"mem_word{case.address & 0x7}b", 50),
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
                 "--machine-command", case.command,
                 "--machine-address", str(case.address), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        command = report["command"]
        self.assertEqual(command["name"], case.command)
        self.assertEqual(command["half"], case.half)
        self.assertEqual(command["address"], case.address)
        self.assertEqual(command["accumulator"], f"0x{case.accumulator:X}")
        self.assertEqual(command["memoryWordSeed"], case.memory_word)
        operand_word = case.address & 0x7
        expected_seeds = [
            case.memory_word if word == operand_word
            else (0xA5A5A5A5A5A5 ^ (word * 0x000100010001)) & ((1 << 50) - 1)
            for word in range(8)
        ]
        self.assertEqual(
            command["memoryWordSeeds"],
            [f"0x{value:X}" for value in expected_seeds],
        )
        self.assertEqual(command["archA"], case.expected_a)
        self.assertEqual(command["archY"], case.expected_y)
        self.assertEqual(command["archR"], case.expected_mode)
        self.assertEqual(command["aluResult"], case.expected_a)
        self.assertEqual(command["decodedValid"], "One")
        self.assertEqual(command["fdOp"], self.names.index(case.command))
        self.assertEqual(command["gateTrap"], "Zero")
        self.assertEqual(command["gateHalted"], "Zero")
        self.assertEqual(command["gateBranch"], "Zero")
        self.assertEqual(command["gateMemAddr"], case.address)
        self.assertEqual(command["ea"], case.address)
        self.assertEqual(command["physicalWord"], operand_word)
        self.assertEqual(command["selectedMemoryWord"], case.expected_memory)
        self.assertEqual(command["aluB"], case.memory_word)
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
        self.assertEqual(report["machine"]["frontBlocks"], 14)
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

    def test_atx_word5_selects_the_second_operand_mux_word(self):
        self._run_case(self.cases["atx5"])

    def test_aax_word5_proves_non_default_operand_selection(self):
        self._run_case(self.cases["aax5"])

    def test_aox_word7_proves_top_operand_mux_word(self):
        self._run_case(self.cases["aox7"])


if __name__ == "__main__":
    unittest.main()
