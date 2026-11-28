"""Cross-language gate-level sequential slices: Python reference vs C# runner.

The slices are small CPU-internal NAND datapaths (adder, K/H next-state,
fetch/decode, logical memory) with explicit DFF capture and explicit
inter-block links.  They are not a complete CPU, not guest execution and not
an electrical/gate-boot proof.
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

import cpu_internal_netlist as CIN  # noqa: E402
import export_gate_machine as EGM  # noqa: E402
from candidate_models import FoldedRU5Memory  # noqa: E402
from decode_block import DecodeBlock  # noqa: E402
from frontend import FetchUnit  # noqa: E402
from memory_block import PageMap  # noqa: E402
from netlist import Logic  # noqa: E402


class _MemoryOracle:
    """PageMap + FoldedRU5Memory mirror of the eight-word gate slice.

    It computes the state *after* each edge from the previous RP/RZ/word
    contents and the current inputs.  No DRAM controller or timing is modelled.
    """

    def __init__(self, pages):
        self.pages = tuple(pages)
        self.page_map = PageMap()
        self.page_map.pages = self.pages
        self.page_map.protection = 0
        self.storage = FoldedRU5Memory(lanes=50)
        self.words = [0] * CIN.MEMORY_WORDS
        self.addr = 0
        self.rz = 0

    def expected(self, inputs):
        address = GateMachineTests._bits_to_int(
            [inputs[f"io.a{bit}"] for bit in range(15)], 15)
        data = GateMachineTests._bits_to_int(
            [inputs[f"io.d{bit}"] for bit in range(CIN.MEMORY_WORD_BITS)],
            CIN.MEMORY_WORD_BITS)
        rz = 0
        for page in range(32):
            if inputs[f"io.rz{page}"] == Logic.ONE:
                rz |= 1 << page
        write = inputs["io.write"] == Logic.ONE

        # Mapping reads the new address but the old RZ/RP cells through pre
        # links; read-out sees the word array before this edge, and the write
        # is captured on the edge itself.
        physical = self.page_map.translate(address)
        protected = bool(self.rz & (1 << (address // 1024)))
        self.page_map.protection = self.rz
        if self.page_map.evaluate_translate(address) != physical:
            raise AssertionError("PageMap NAND translate disagrees with integer path")
        if self.page_map.evaluate_protected(address) != protected:
            raise AssertionError("PageMap NAND protection disagrees with integer path")

        target = physical & (CIN.MEMORY_WORDS - 1)
        read_value = self.words[target]
        if write:
            self.words[target] = data
            self.storage.write_raw(target, data)

        result = {}
        for page in range(32):
            for bit in range(5):
                result[f"rp{page}b{bit}"] = (self.pages[page] >> bit) & 1
            result[f"rz{page}"] = (rz >> page) & 1
        for bit in range(15):
            result[f"addr{bit}"] = (address >> bit) & 1
            result[f"phys{bit}"] = (physical >> bit) & 1
        result["prot"] = int(protected)
        for word in range(CIN.MEMORY_WORDS):
            for bit in range(CIN.MEMORY_WORD_BITS):
                result[f"word{word}b{bit}"] = (self.words[word] >> bit) & 1
        for bit in range(CIN.MEMORY_WORD_BITS):
            result[f"dout{bit}"] = (read_value >> bit) & 1

        self.rz = rz
        self.page_map.protection = rz
        self.addr = address
        return result


class GateMachineTests(unittest.TestCase):
    steps = 8
    width = 4
    fetch_layout = {
        "k": (15, 0), "h": (1, 15), "w": (24, 16), "op": (7, 40),
        "ea": (15, 47), "reg": (4, 62), "long": (1, 66),
    }

    @staticmethod
    def _level_int(level):
        if level == Logic.ONE:
            return 1
        if level == Logic.ZERO:
            return 0
        raise AssertionError(f"Unexpected level: {level!r}")

    @staticmethod
    def _bits_to_int(levels, count, offset=0):
        result = 0
        for bit, level in enumerate(levels[offset:offset + count]):
            if level == Logic.ONE:
                result |= 1 << bit
            elif level != Logic.ZERO:
                raise AssertionError(f"Unexpected level at bit {offset + bit}: {level!r}")
        return result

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

    def test_slice_structure_is_explicit(self):
        spec = CIN.build_slice(self.width)
        self.assertEqual([name for name, _ in spec.circuits], ["adder", "reg"])
        self.assertEqual(len(spec.dff), self.width)
        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 8, "mid": 4, "post": 4})
        self.assertTrue(all(not record["q"].startswith("reg.") for record in spec.dff))

    def test_export_is_deterministic(self):
        spec = CIN.build_slice(self.width)
        with tempfile.TemporaryDirectory() as left, tempfile.TemporaryDirectory() as right:
            a = EGM.export_slice(spec, Path(left) / "a")
            b = EGM.export_slice(spec, Path(right) / "b")
            self.assertEqual(a.binary.read_bytes(), b.binary.read_bytes())
            manifest_a = json.loads(a.manifest.read_text(encoding="utf-8"))
            manifest_b = json.loads(b.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest_a["format"]["binary_sha256"],
                             manifest_b["format"]["binary_sha256"])
            self.assertEqual(manifest_a["schema"], "besm6-gate-machine-netlist-v2")
            self.assertEqual(manifest_a["slice"]["kind"], "adder")
            self.assertFalse(manifest_a["verified"])
            self.assertEqual(manifest_a["timing_status"], "unknown")
            self.assertEqual(manifest_a["format"]["pre_links"], 8)
            self.assertEqual(manifest_a["format"]["mid_links"], 4)
            self.assertEqual(manifest_a["format"]["post_links"], 4)

    def test_csharp_matches_python_state_trace(self):
        reference = CIN.GateMachineReference(CIN.build_slice(self.width))
        expected = []
        for _ in range(self.steps):
            reference.step()
            expected.append(CIN.state_hash(reference.state()))
        self.assertEqual(len(expected), self.steps)

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(CIN.build_slice(self.width),
                                      Path(directory) / "netlist")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(self.steps), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["schema"], "besm6-gate-machine-run-v1")
            self.assertEqual(report["machine"]["version"], 2)
            self.assertEqual(report["machine"]["gates"], 58)
            self.assertEqual(report["machine"]["links"], 16)
            self.assertEqual(report["machine"]["dff"], self.width)
            self.assertEqual(report["steps"], self.steps)
            self.assertEqual(report["stateTrace"], expected)
            self.assertEqual(report["stateSha256"], expected[-1])
            self.assertTrue(all(value in "01XZ" for value in report["finalState"]))
            self.assertEqual(report["guestExecution"], "none")
            self.assertFalse(report["hardwareOsBootProven"])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")

    def test_csharp_rejects_tampered_manifest_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(CIN.build_slice(self.width),
                                      Path(directory) / "netlist")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            manifest["format"]["binary_sha256"] = "0" * 64
            export.manifest.write_text(json.dumps(manifest), encoding="utf-8")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory), "--machine-steps", "1"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("hash mismatch", run.stdout + run.stderr)

    def test_csharp_accepts_legacy_v2_manifest_without_slice_kind(self):
        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(CIN.build_slice(self.width),
                                      Path(directory) / "legacy-netlist")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            manifest["slice"].pop("kind")
            export.manifest.write_text(json.dumps(manifest), encoding="utf-8")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory), "--machine-steps", "1"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(json.loads(run.stdout)["machine"]["kind"], "adder")

    def test_kh_slice_structure_is_explicit(self):
        spec = CIN.build_kh_slice()
        self.assertEqual(spec.kind, "kh")
        self.assertEqual(spec.width, 16)
        self.assertEqual([name for name, _ in spec.circuits], ["kh", "reg"])
        self.assertEqual(
            [record["name"] for record in spec.dff],
            [f"q{index}" for index in range(15)] + ["h"],
        )
        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 32, "mid": 16, "post": 16})
        self.assertEqual(len(spec.external_inputs), 18)
        self.assertIn("kh.branch", spec.external_inputs)
        self.assertIn("kh.branch_addr14", spec.external_inputs)
        self.assertIn("reg.load", spec.external_inputs)
        self.assertIn("reg.clear", spec.external_inputs)

    def test_kh_next_reference_matches_fetch_unit(self):
        unit = FetchUnit()
        vectors = (
            (0, 0, False, 0),
            (0, 1, False, 0),
            (1, 1, False, 0),
            (0x7FFF, 1, False, 0),
            (0x3FFE, 0, True, 0x7FFF),
            (0x1234, 1, True, 0x4BCD),
        )
        for k, h, branch, address in vectors:
            unit.k, unit.half = k, h
            gate = unit.next_state_gate(branch, address)
            if branch:
                unit.branch(address)
            else:
                unit.advance()
            expected = (unit.k, unit.half)
            self.assertEqual(gate, expected)
            self.assertEqual(CIN.kh_next_reference(k, h, int(branch), address), expected)

    def test_kh_reference_follows_next_state_and_register_contract(self):
        spec = CIN.build_kh_slice()
        machine = CIN.GateMachineReference(spec)
        for step in range(24):
            inputs = CIN.step_inputs(step, spec)
            levels = machine.state()
            k = self._bits_to_int(levels, 15)
            h = int(levels[15] == Logic.ONE)
            self.assertIn(levels[15], (Logic.ZERO, Logic.ONE))
            branch = int(inputs["kh.branch"] == Logic.ONE)
            address = self._bits_to_int(
                [inputs[f"kh.branch_addr{index}"] for index in range(15)], 15)
            expected_k, expected_h = CIN.kh_next_reference(k, h, branch, address)
            if inputs["reg.clear"] == Logic.ONE:
                expected_k, expected_h = 0, 0
            elif inputs["reg.load"] == Logic.ZERO:
                expected_k, expected_h = k, h
            machine.step(inputs)
            after = machine.state()
            self.assertEqual(
                (self._bits_to_int(after, 15), int(after[15] == Logic.ONE)),
                (expected_k, expected_h),
                f"step {step}",
            )

    def test_kh_csharp_matches_python_state_trace(self):
        spec = CIN.build_kh_slice()
        reference = CIN.GateMachineReference(spec)
        expected = []
        for _ in range(20):
            reference.step()
            expected.append(CIN.state_hash(reference.state()))

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / "kh-netlist")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["slice"]["kind"], "kh")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(len(expected)), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["schema"], "besm6-gate-machine-run-v1")
            self.assertEqual(report["machine"]["kind"], "kh")
            self.assertEqual(report["machine"]["width"], 16)
            self.assertEqual(
                report["machine"]["gates"],
                sum(len(circuit.gates) for _, circuit in spec.circuits),
            )
            self.assertEqual(report["machine"]["links"], len(spec.links))
            self.assertEqual(report["machine"]["dff"], 16)
            self.assertEqual(len(report["finalState"]), 16)
            self.assertEqual(report["steps"], len(expected))
            self.assertEqual(report["stateTrace"], expected)
            self.assertEqual(report["stateSha256"], expected[-1])
            self.assertFalse(report["hardwareOsBootProven"])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")

    def test_fetch_decode_slice_structure_is_explicit(self):
        spec = CIN.build_fetch_decode_slice()
        self.assertEqual(spec.kind, "fetch_decode")
        self.assertEqual(spec.width, 67)
        self.assertEqual(
            [name for name, _ in spec.circuits],
            ["kh", "decode", "fetch_input", "control"],
        )
        self.assertEqual(len(spec.dff), 67)
        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 40, "mid": 0, "post": 67})
        self.assertEqual(len(spec.external_inputs), 42)
        self.assertIn("fetch_input.w23", spec.external_inputs)
        self.assertIn("control.load", spec.external_inputs)
        self.assertIn("control.clear", spec.external_inputs)
        self.assertTrue(all(record["load"] == "control.load" for record in spec.dff))
        self.assertTrue(all(record["clear"] == "control.clear" for record in spec.dff))

    def test_fetch_decode_reference_matches_decode_and_fetch_oracles(self):
        spec = CIN.build_fetch_decode_slice()
        machine = CIN.GateMachineReference(spec)
        decoder = DecodeBlock()
        for step in range(16):
            inputs = CIN.step_inputs(step, spec)
            levels = machine.state()
            k = self._bits_to_int(levels, *self.fetch_layout["k"])
            h = self._bits_to_int(levels, *self.fetch_layout["h"])
            branch = int(inputs["kh.branch"] == Logic.ONE)
            address = self._bits_to_int(
                [inputs[f"kh.branch_addr{index}"] for index in range(15)], 15)
            half = self._bits_to_int(
                [inputs[f"fetch_input.w{index}"] for index in range(24)], 24)
            previous_half = self._bits_to_int(levels, *self.fetch_layout["w"])
            next_k, next_h = CIN.kh_next_reference(k, h, branch, address)
            command = decoder.decode(previous_half)
            expected = {
                "k": next_k,
                "h": next_h,
                "w": half,
                "op": command.index,
                "ea": command.addr,
                "reg": command.reg,
                "long": int(command.is_long),
            }
            if inputs["control.clear"] == Logic.ONE:
                expected = {name: 0 for name in expected}
            elif inputs["control.load"] == Logic.ZERO:
                expected = {
                    name: self._bits_to_int(levels, *self.fetch_layout[name])
                    for name in expected
                }
            machine.step(inputs)
            after = machine.state()
            for name, (count, offset) in self.fetch_layout.items():
                self.assertEqual(
                    self._bits_to_int(after, count, offset), expected[name],
                    f"step {step} field {name}",
                )

    def test_fetch_decode_csharp_matches_python_state_trace(self):
        spec = CIN.build_fetch_decode_slice()
        reference = CIN.GateMachineReference(spec)
        expected = []
        for _ in range(20):
            reference.step()
            expected.append(CIN.state_hash(reference.state()))

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / "fetch-decode-netlist")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["slice"]["kind"], "fetch_decode")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(len(expected)), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["machine"]["kind"], "fetch_decode")
            self.assertEqual(report["machine"]["width"], 67)
            self.assertEqual(
                report["machine"]["gates"],
                sum(len(circuit.gates) for _, circuit in spec.circuits),
            )
            self.assertEqual(report["machine"]["links"], len(spec.links))
            self.assertEqual(report["machine"]["dff"], 67)
            self.assertEqual(len(report["finalState"]), 67)
            self.assertEqual(report["stateTrace"], expected)
            self.assertEqual(report["stateSha256"], expected[-1])
            self.assertFalse(report["hardwareOsBootProven"])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")

    def test_memory_slice_structure_is_explicit(self):
        spec = CIN.build_memory_slice()
        self.assertEqual(spec.kind, "memory")
        self.assertEqual(spec.width, 673)
        self.assertEqual(CIN.MEMORY_WIDTH, 673)
        self.assertEqual(len(spec.dff), 673)
        self.assertEqual(
            [name for name, _ in spec.circuits],
            ["mapping", "word_select", "read_out", "io"],
        )
        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 608, "mid": 6, "post": 673})
        self.assertEqual(len(spec.external_inputs), 101)
        self.assertIn("io.a14", spec.external_inputs)
        self.assertIn("io.d49", spec.external_inputs)
        self.assertIn("io.rz31", spec.external_inputs)
        names = [record["name"] for record in spec.dff]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names[0], "rp0b0")
        self.assertEqual(names[160], "rz0")
        self.assertEqual(names[192], "addr0")
        self.assertEqual(names[207], "phys0")
        self.assertEqual(names[222], "prot")
        self.assertEqual(names[223], "word0b0")
        self.assertEqual(names[623], "dout0")
        self.assertTrue(all(record["clear"] == "io.clear" for record in spec.dff))
        self.assertTrue(all(record["hold"] == "io.$zero" for record in spec.dff))
        self.assertEqual(
            spec.dff[0]["initial"], CIN.MEMORY_INITIAL_PAGES[0] & 1)
        self.assertEqual(
            spec.dff[1]["initial"], (CIN.MEMORY_INITIAL_PAGES[0] >> 1) & 1)

    def test_memory_reference_matches_page_map_and_storage(self):
        spec = CIN.build_memory_slice()
        machine = CIN.GateMachineReference(spec)
        oracle = _MemoryOracle(CIN.MEMORY_INITIAL_PAGES)
        for step in range(20):
            inputs = CIN.step_inputs(step, spec)
            expected = oracle.expected(inputs)
            machine.step(inputs)
            for record, level in zip(spec.dff, machine.state()):
                self.assertEqual(
                    self._level_int(level), expected[record["name"]],
                    f"step {step} {record['name']}",
                )
        for word in range(CIN.MEMORY_WORDS):
            self.assertEqual(oracle.storage.read_raw(word), oracle.words[word])

    def test_memory_clear_precedes_load_and_hold(self):
        spec = CIN.build_memory_slice()
        machine = CIN.GateMachineReference(spec)
        for _ in range(3):
            machine.step()
        inputs = dict(CIN.step_inputs(3, spec))
        inputs["io.clear"] = Logic.ONE
        machine.step(inputs)
        self.assertTrue(all(level == Logic.ZERO for level in machine.state()))

    def test_memory_csharp_matches_python_state_trace(self):
        spec = CIN.build_memory_slice()
        reference = CIN.GateMachineReference(spec)
        expected = []
        for _ in range(20):
            reference.step()
            expected.append(CIN.state_hash(reference.state()))

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / "memory-netlist")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["slice"]["kind"], "memory")
            self.assertEqual(manifest["slice"]["width"], 673)
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(len(expected)), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["machine"]["kind"], "memory")
            self.assertEqual(report["machine"]["width"], 673)
            self.assertEqual(
                report["machine"]["gates"],
                sum(len(circuit.gates) for _, circuit in spec.circuits),
            )
            self.assertEqual(report["machine"]["links"], len(spec.links))
            self.assertEqual(report["machine"]["dff"], 673)
            self.assertEqual(len(report["finalState"]), 673)
            self.assertEqual(report["steps"], len(expected))
            self.assertEqual(report["stateTrace"], expected)
            self.assertEqual(report["stateSha256"], expected[-1])
            self.assertFalse(report["hardwareOsBootProven"])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")


if __name__ == "__main__":
    unittest.main()
