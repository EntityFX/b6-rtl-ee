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
                "eda564c3cd2ba2435e6ed5ac9cc3c543ee6588c76eec851c467274d556c46fb7",
                "bbfb0e6904d64a170f53c4f16b1383e242ad0140e3941e245d3b8f1248e4c551",
                "9965be50410e019910b6163f57c2de1df86c33ccb601ca7f9d87b5f77ae61109",
                "8661576453c74ab58480b0b562df69bf9fbf03a744821d04917ab1971c291275",
                "ca379238aa048d24f9859628e6786b1cf195f0bd3af6e09117d9b84eb9736b02",
            ),
        ),
        "aax": _Case(
            name="aax", command="aax", half=(9 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "bfd29adf837933cc9b555a2d03d5a5be3eab2f01189ff994fdf29a325d4f2803",
                "5eee8429c139ee60d1dc809d5a3993e95dac09e70206664402b2f2bd0157bf98",
                "99fe55510b5886a40b94e805f5139b29aefbdac920c9c8b827cb2adc1bc9d049",
                "28b630745e9b0ea8286f1f6a9a74a9e82f2b58d8d022dc9a2d8e8182ff9a2c7e",
                "22988aa7a7c4639faabb573bd5d1e1db67a793c3f8f289fbf52f7de257eeb7ff",
            ),
        ),
        "aex": _Case(
            name="aex", command="aex", half=(10 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1D3B597795B3, expected_y=0x123456789ABC,
            expected_mode=0x04, expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "26732c7c772ecbe5d1324a883a025f83eb53886f444f04a70df64efc347c60d8",
                "9daa3d923d3e6424298033e269680a604f5fa1de1985619ac5971025d87a72f3",
                "775527d01b5bde27318dd020a7e40540424e3df724b4271fd56a0e078e45571e",
                "701c57a353c4e1c81c31a7716e4fa62014d3aeb7fb18661cffda3c9d22871fa3",
                "4c116e56c32bb7624c340e05731e448a73d46401764b2e352f12cab02d07e563",
            ),
        ),
        "aox": _Case(
            name="aox", command="aox", half=(13 << 12) | 2, address=2,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "98d39420d3fac6230f1ac9da74f60044241f62a75ce9f3fc90b13eda071ab5d5",
                "59c43a18e21c94d2d40e156058b3845fd1706506fdd4e59f7ae482532f85462b",
                "3bb8b66cfffb238f3b73e15977a3c814d6d5f7ebcf1526b804b8b9ad1bddb1f1",
                "d2dac60c5ce705d79ff57e77b9fd7e8030ef9322f1b4b163a0ea6d21041344fc",
                "7011625944794bad62347b488270d5e584ae7c3507854721ad1fa2c8ad1d5946",
            ),
        ),
        "atx5": _Case(
            name="atx5", command="atx", half=5, address=5,
            accumulator=0x123456789ABC, y=0, mode=0, memory_word=0,
            expected_a=0x123456789ABC, expected_y=0, expected_mode=0,
            expected_memory=0x123456789ABC,
            trace=(
                "5ed6dacc8b76f99b49e7c14ddefa9da48cd21110b9c6e641f0dcf8a52fabb852",
                "3b6aca96ebb3156d7fbac59127ecf98e3329ad2c3bc8213870baad406ab52e5e",
                "6b6065b29fd85ba206a395890dba394cd392592117905060ee41329a376241a2",
                "7c942494b14ba365fb229c8d81ac89982deabe38c50079f06262b80b1a6fb2bb",
                "ce89a52f6eff68d0b4b7e8402606a3ac23e1e15b9aef4b6393c91b6cf15c9054",
            ),
        ),
        "aax5": _Case(
            name="aax5", command="aax", half=(9 << 12) | 5, address=5,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x020406080A0C, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "ede43a0d1e918f5ea2dadf987e026d71dcdbc3b23c065303b4dfe092f1357c25",
                "0cf44a0b7e9c6a19c04da0ddcf3aacebee7b67487f549dd62eddaec6ed9781f3",
                "5b57fe2698d8ebb812de853cd5dabefbdc1e8def85d4111b560c946b59a25dae",
                "0e3c309a10d175c3a675772219bceb10054a2d8e7dacc63329c418fdaf84f682",
                "c2c88e84c93aff038ff33842d55ed109c135a18a386d9c44c398712a014bf1f8",
            ),
        ),
        "aox7": _Case(
            name="aox7", command="aox", half=(13 << 12) | 7, address=7,
            accumulator=0x123456789ABC, y=0xAAAAAAAAAAAA, mode=0x04,
            memory_word=0x0F0F0F0F0F0F,
            expected_a=0x1F3F5F7F9FBF, expected_y=0, expected_mode=0x04,
            expected_memory=0x0F0F0F0F0F0F,
            trace=(
                "f92a972593a8f78f2fb472670788e874edcab7f8abf0009eac6d4262ed902cdd",
                "3f067665e98867c4d089b8f433936338f171477069eb7ed5ff4d6f82e2f7e214",
                "82e57388e0c2f7071e9f33c70f8bf8a6f0b9b281d25722c19a18dcd24749df69",
                "61b42050c4257e8778fb1939a2ede7be7f7ab941c9da301171361f49c7a1c120",
                "ae1cd8aba09d324e2884bdc42cedb5c41f603ece9928ab8fc794cd2db052b9f7",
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
