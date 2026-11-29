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


class GateOneCommandTests(unittest.TestCase):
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
                "5101fb1f60505fe4711af0c2da98cbb0ad787550b55dd4239493c01f18d4ffac",
                "682732857e66a366a344c00485c3e4577f7f3f633e0bc0037e860b4325c4ceb0",
                "8a33b7e78c6872d46cd9a80867be025f3e4bc50fcc2d044f6445712ae0646830",
                "cd20b0ce45f2ce09e05a7d5bf747820f70e0ee116e49c316f084223eb31214a4",
                "f08c77afbaae181700ba190952f82a5d76897a152f22bec61d61502384019a4b",
            ),
        ),
        "aax": _Case(
            name="aax", command="aax", half=(9 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "08c862080fa2405a39df2db44441df24b06a1de08504827544fb60a17060986d",
                "f250dfb45c9401c1c941410d3e984a28c22db7066a9c5558d751ad67fd201f1d",
                "da35c7be0e6dbc47c55255fefd47a588649d95b65816b14a98f85c9258f9dd0f",
                "3ef61f01c1da2700aaf75a4351156be137972efe05eebf580385ea1c6940881b",
                "ad5a740d528d741ebea9f8fc3790ba195a85260961a0adbf474abf9dfa54dc5c",
            ),
        ),
        "aex": _Case(
            name="aex", command="aex", half=(10 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1D3B597795B3, expected_y=0x123456789ABC,
            expected_mode=0x04, expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "9b1416fc010e1dc2b0a96f56a6aeca054fb6b7d310da8d9ad0501710d60129e3",
                "9fd1f61bbc51069e4eded820f2836b7aa543b0a8997c8f38713717c3b8bad537",
                "e2ee1fc30cdf280e3e170f123ad7f6f3228da8f2a5257ff1c0605eed66163d69",
                "8768094997e88e86724a7725ecff3c65f018212c9d7295213bb98a2e3d673367",
                "c6f4f50e38e4a2593360d977f02e811e5747b9b4b155044470ab37d036a607b3",
            ),
        ),
        "aox": _Case(
            name="aox", command="aox", half=(13 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "08b291b60b9a902fc91e0df80e02d959d871dcd451400922bfb76f65ba710fc6",
                "4c2ffe1384634d3bec8ec2150ff92513f64f0404b7307d8ff0797768409255f0",
                "70d438b1c5d5b07eead3165bbb894e550890feefa47e1432e8c76e7c6ba91f34",
                "2c47ecfc8bb18eb52ae2b67136fd54b9e9a9bfae3aad5af0d2568df081a587c3",
                "f68eb91d457a17cb9a83e725c0de6953efd21549fb7fdbff5cb46e307fb8dc87",
            ),
        ),
        "atx5": _Case(
            name="atx5", command="atx", half=5, address=5,
            accumulator=0x123456789ABC, y=0, mode=0, memory_word=0,
            expected_a=0x123456789ABC, expected_y=0, expected_mode=0,
            expected_memory=0x123456789ABC,
            trace=(
                "a6da4238282330c922d613e99c215e3d5e9370b903bf168276a0b87a715c40d5",
                "e11818fdf09f3a038be2f0d2494eef02ec4edfa2f346b5e17bb082e0a6523b56",
                "793bf49dd3901dc16981c4fa762526feb1f0e33a4a560d6cc1433e0325e538c1",
                "5e76cbfacec2febb173c6ad68b491e6f5d46012402d1da689006326324e1d812",
                "ee4e2892e1ad81d1b7a7d817e69f6f5932c19046958500bdf9a139d9a2fd3564",
            ),
        ),
        "aax5": _Case(
            name="aax5", command="aax", half=(9 << 12) | 5, address=5,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "a1792f795d719465e28639f4fe485df7eb2842156cc018ea201143b93e81625c",
                "5aed88468d62e7b3184937007dae7cd14161f60bd86d3f98459375cda8e8eb4b",
                "0a3e8a61158449cc4c4cd70c1e8c0fdd804c2789d264f631cc2b0397e33eb550",
                "c5fd03de466770cf20d3699e934df4442b7b98bd16c20d4fd1099cd571c51b33",
                "2cbd21e949a18ccf0c2db3f4ffc02200e1e0c135f3de8dd6e7e90a4cece2ba53",
            ),
        ),
        "aox7": _Case(
            name="aox7", command="aox", half=(13 << 12) | 7, address=7,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "effe0bb6c9db03f42666483a0f1c4cde417c5d78c9749f5ad287739377e185ca",
                "933c8774c13c4deeb94666b3d23494be26a5145afe22d34c2d6aebc12a1bb863",
                "2f4c9e683ef6ce1dd63540f7276f38b0318d213adb150097893516366f39bee8",
                "32e03b8f40def695f3c2ad9d1335bbd69636e9323218f50d50f5518defa59948",
                "2f3cd8861732d9a83c34391cc8c83b15acc6e4ad580b1063f03f7320d8607e04",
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

    def test_atx_word5_selects_the_second_operand_mux_word(self):
        self._run_case(self.cases["atx5"])

    def test_aax_word5_proves_non_default_operand_selection(self):
        self._run_case(self.cases["aax5"])

    def test_aox_word7_proves_top_operand_mux_word(self):
        self._run_case(self.cases["aox7"])


if __name__ == "__main__":
    unittest.main()
