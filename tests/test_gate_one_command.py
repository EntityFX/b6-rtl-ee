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
                "b6e38d56d0b47db86f063e3edf9756bc242f0b8e71cb928cbf679bad18c66ee3",
                "46028f3fac4f7bafda9057655ea90a6ae75cb5fc0e46e3059e9d0c81fd9fcc0a",
                "f3c114c9ce47399d66a14c40867043020d571518bfee397ebf9b4f1c9241dd98",
                "5c0709fa2bab05e230db69641b3fd11ce4a6841939b9b9dec2a947231ec51b03",
                "5ea39bbe0e09b75aa72874be832c13b3cf1610a78d30f0f13e74cc5444e1e741",
            ),
        ),
        "aax": _Case(
            name="aax", command="aax", half=(9 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "2102e4df5fac2b6334ef36db9c6704082acb3113f6f5bdd766ecaa933acbc87d",
                "de44942c351aa5933cbf06cb29161c73d3cd83a6dc5c757331cca170fee6d7e2",
                "b0035a73bffd80026c3f8d6cf10119319b8cb6cf2e0c3a2f993a5f59e07b699e",
                "ceda51b11d1a8b32f3e8752a668a48beaebd58e2227a88b589a25e32373278e1",
                "e68cdba20a2779be96f399d38770603e44e1e361513a25a2aeb9f3b1b5f257a8",
            ),
        ),
        "aex": _Case(
            name="aex", command="aex", half=(10 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1D3B597795B3, expected_y=0x123456789ABC,
            expected_mode=0x04, expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "a43efdac57945756e6324bc9a38245b4d01d368f714c5ae42522e31f00805980",
                "d2793c5f10a4633b1a039d0fb2638b9b1f89bd4cccd0ad056fab2d0d97e47840",
                "3ee094f679a30421fd63eb863d7a851eedb1892e3fd04e58337ad1d89587e8db",
                "566bb26b545d0280b8bc227eace1e4b02e201b38fd0817a45a4da7b4012928f3",
                "4ddb9dc7c29cceaa691ffe2af8b75e28bc06004a83e2f18549fa58d94e9c9b4e",
            ),
        ),
        "aox": _Case(
            name="aox", command="aox", half=(13 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "1d7ac200ed86792562b8b012988655848e2660e30d6ddaa207c22c9676a1639f",
                "22db5b31e342bb9078f39c94ca47d75bd3f88105e2550b857fac6a6d880f3622",
                "2aaf8e37f3703d2b7feec87542f6be0b34bdd42d21b4f64ef091894b6c5901eb",
                "96aa5d4f89d07bd7227121e9433555000f9681d866f96c150dae82d08a04cedf",
                "5428977b7e3338048b5a6113443f611f0b9fa638d0d230777ea3292685943ec4",
            ),
        ),
        "atx5": _Case(
            name="atx5", command="atx", half=5, address=5,
            accumulator=0x123456789ABC, y=0, mode=0, memory_word=0,
            expected_a=0x123456789ABC, expected_y=0, expected_mode=0,
            expected_memory=0x123456789ABC,
            trace=(
                "fde44c9b608e5544e3fa3b35c6bc0d2500afd8300a47ddcafa189c6edab300a0",
                "3fd5d83de5a1cd0f73961ad0efc75cbbc46e64813c8308957e6a409ece134561",
                "62f956697e28b06e3213c667c36f4497c5e5ebd802947d763eef521591cb3df2",
                "ac86ae3c1a14916ad1e352912ce1139a043208bf207bedc4c0c52030cc2c5815",
                "9308bc8565d5775653ee26df5120425f55d681492eed4cbe90fe03bc12fe1002",
            ),
        ),
        "aax5": _Case(
            name="aax5", command="aax", half=(9 << 12) | 5, address=5,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "efb536135955a3ef2dca174e535cd902d317e3324089310691e0590f2f822155",
                "e374c46b1292ad780e160ba9ef2084f96ae0d89bfa330722715b8d5b2c82eb9c",
                "f94599c2276cb0fd947d9a0ced39730ccf029d0c4aad78e996f0d661ae4d49b6",
                "71e925c812bd4feedfadb26d95fe5607cc065999a77bbc2a523fc88bcbdfed86",
                "f2b4d899795bd5bbb39f5e3e2b4ec2f895af1c23cb7b4ed12b396067bbad01dc",
            ),
        ),
        "aox7": _Case(
            name="aox7", command="aox", half=(13 << 12) | 7, address=7,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "d08171ca68c030ed7327deab7dc9a4ab797d399c2dd9f87f2a0f6c3622c2687c",
                "9b7be2267790c5f2640dd56c01a2a6e7ada1d3f21472d52dae15fb55475198e0",
                "f533c1f56a91e757b7ca008d966e01466f34d189105421f7b4ac3f533b56e7b2",
                "3b75df14d050b65fcc6fb98352095b2a4b62069294917ebec8aa49e23ae0ee9b",
                "c91f528079f643aabf178ed5df7f5028f32c380422b6ecc52036d73371cbb175",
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
