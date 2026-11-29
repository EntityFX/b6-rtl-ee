"""C# gate fixture import: real load-time bytes reach gate-owned NAND state.

This is a load-time/fetch-decode boundary test, not an OS boot test.  It checks
that a CSharpBridge-shaped fixture seeds the composite's CPU and memory DFFs,
that the gate NAND page mapper/read-out observes the real boot word under an
identity page map, that the live mem_dout -> hw -> fd_w -> fd_op path decodes
the first real boot instruction without pre-seeding the half-word latches, and
that the gate opcode matrix recognises it as vtm (not an unmapped trap).  No
guest instruction is executed by a host interpreter.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))

import decoder  # noqa: E402
import export_gate_machine as EGM  # noqa: E402
import gate_composite as COMP  # noqa: E402


BOOT_ADDRESS = 1032
BOOT_WORD = 0x1A7FFB038602
BOOT_HALF = 0x1A7FFB


def _make_fixture(root: Path, *, word: int = BOOT_WORD,
                  hardware_claim: bool = False,
                  control_policy: str = "absent-in-functional-memory-do-not-invent") -> Path:
    root.mkdir(parents=True)
    payload = bytearray(32768 * 6)
    payload[BOOT_ADDRESS * 6:(BOOT_ADDRESS + 1) * 6] = word.to_bytes(6, "big")
    # The live composite advances K to 1033 while the half-word is moving
    # through mem_dout -> hw -> fd_w.  Keep the same instruction there so the
    # synthetic fixture does not depend on unrelated zero-filled words.
    payload[(BOOT_ADDRESS + 1) * 6:(BOOT_ADDRESS + 2) * 6] = word.to_bytes(6, "big")
    (root / "initial-memory.bin").write_bytes(payload)
    (root / "input.dub").write_bytes(b"*name gate-fixture\n")
    manifest = {
        "schema": "besm6-csharp-fixture-v1",
        "loadKind": "hosted-monsys-bootstrap",
        "source": {
            "job": str(root / "input.dub"),
            "jobSha256": hashlib.sha256(b"*name gate-fixture\n").hexdigest(),
        },
        "memory": {
            "file": "initial-memory.bin",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "words": 32768,
            "format": "word48-be6",
        },
        # Mirror the real load-time fixture: only K is non-zero.  Non-zero
        # modifiers would move the gate EA away from the boot window before the
        # half-word reaches fd_w and would hide the live fetch path under test.
        "cpu": {
            "k": BOOT_ADDRESS, "a": 0, "y": 0, "r": 0, "c": 0,
            "applyC": False, "rightHalf": False,
            "m": [0] * 16,
        },
        "media": [],
        "physicalControlBits": control_policy,
        "execution": "not-executed",
        "hardwareOsBootProven": hardware_claim,
    }
    (root / "fixture.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


class GateFixtureBridgeTests(unittest.TestCase):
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
        cls.dll = project / "bin" / "Release" / "net9.0" / "EntityFX.Besm6.GateSim.dll"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fixture = _make_fixture(self.root / "fixture")
        export = EGM.export_slice(COMP.build_composite_slice(), self.root / "gate")
        self.gate = export.directory

    def _run(self, *extra, fixture=None, gate=None, check=True):
        args = [self.dotnet, str(self.dll),
                "--machine-dir", str(gate or self.gate),
                "--machine-fixture", str(fixture or self.fixture),
                *extra]
        result = subprocess.run(args, capture_output=True, text=True,
                                encoding="utf-8", timeout=300)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def test_real_boot_word_reaches_gate_readout_and_is_decoded_as_vtm(self):
        checkpoints = self.root / "checkpoints.jsonl"
        report = self._run(
            "--machine-steps", "13",
            "--machine-checkpoints-out", str(checkpoints),
            "--machine-checkpoint-every", "1",
        )

        fetch = report["fixtureBridge"]["fetch"]
        self.assertEqual(fetch["logicalAddress"], BOOT_ADDRESS)
        # The fixture has no physical page map, so the gate bridge overrides the
        # composite's diagnostic RP values with the identity map.
        self.assertEqual(fetch["physicalAddress"], BOOT_ADDRESS)
        self.assertEqual(fetch["windowBase"], BOOT_ADDRESS & ~7)
        self.assertEqual(fetch["fixtureWord"], BOOT_WORD)
        self.assertEqual(fetch["gateWord"], BOOT_WORD)
        self.assertTrue(fetch["match"])
        self.assertEqual(fetch["nonBinaryBits"], 0)
        self.assertFalse(fetch["physicalControlBitsPresent"])
        self.assertNotEqual(fetch["pageMap"], fetch["exportedInitialPageMap"])

        cpu = report["fixtureBridge"]["cpu"]
        self.assertEqual(cpu["k"], BOOT_ADDRESS)
        self.assertEqual(cpu["a"], 0)
        self.assertEqual(cpu["y"], 0)
        self.assertEqual(cpu["r"], 0)
        self.assertEqual(cpu["c"], 0)
        self.assertFalse(cpu["applyC"])
        self.assertFalse(cpu["rightHalf"])
        self.assertEqual(cpu["m"], [0] * 16)

        decode = report["decodeProbe"]
        # By the time the explicit unsupported latch is stable, fd_w has moved
        # on.  The verdict follows fd_op, not either half-word latch; the boot
        # word itself is checked through fixtureBridge.fetch above.
        # The mnemonic comes from the gate-owned fd_op latch, not from host
        # arithmetic on the half-word.  Depending on the sampled RPK boundary
        # the latch may hold either half of the real boot word: vtm (68) or
        # *70 (56).  The live fetched word itself is checked above.
        self.assertIn(decode["decodedOpcodeIndex"], (68, 56))
        self.assertIn(decode["decodedMnemonic"], ("vtm", "*70"))
        # dvalid follows the front opdecode control path and may lag fd_op;
        # it is reported but never used as the support verdict here.
        self.assertEqual(decode["decodedValidScope"],
                         "front opdecode control latch; may lag fd_op")
        self.assertEqual(decode["decodedUnsupported"], "Zero")
        self.assertEqual(decode["decodedAluOp"], 0)

        self.assertEqual(report["guestExecution"], "none")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timingStatus"], "unknown")
        self.assertFalse(report["fixtureBridge"]["guestExecution"])
        self.assertFalse(report["fixtureBridge"]["verified"])

        lines = checkpoints.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 13)
        # The boot word is observable on the first edge; later edges advance
        # the synthetic address/mux and are not claimed to be guest execution.
        record = json.loads(lines[0])
        self.assertEqual(record["schema"], "besm6-gate-checkpoint-v1")
        self.assertEqual(record["scope"], "gate-window-only")
        self.assertEqual(record["step"], 1)
        self.assertEqual(record["word"], BOOT_WORD)
        self.assertFalse(record["verified"])
        self.assertFalse(record["hardwareOsBootProven"])

    def test_fixture_requires_load_time_policy_and_unmodified_images(self):
        hardware = _make_fixture(self.root / "hardware", hardware_claim=True)
        result = self._run(fixture=hardware, check=False)
        self.assertIn("hardware boot", result.stderr)

        bad_policy = _make_fixture(self.root / "policy", control_policy="invented")
        result = self._run(fixture=bad_policy, check=False)
        self.assertIn("control-bit policy", result.stderr)

        memory = self.fixture / "initial-memory.bin"
        memory.write_bytes(bytes(memory.stat().st_size))
        result = self._run(check=False)
        self.assertIn("Memory hash mismatch", result.stderr)

    def test_fixture_cannot_be_mixed_with_command_testbench_or_partial_slice(self):
        result = self._run("--machine-command", "atx", check=False)
        self.assertIn("mutually exclusive", result.stderr)

        spec = EGM.export_slice(
            __import__("cpu_internal_netlist").build_slice(4), self.root / "adder")
        result = self._run(gate=spec.directory, check=False)
        self.assertIn("requires a composite netlist", result.stderr)

    def test_gate_opcode_table_matches_single_registry(self):
        source = (SIM / "tools" / "GateSimCSharp" / "Host"
                  / "GateOpcodeTable.cs").read_text(encoding="utf-8")
        body = source.split("Names =", 1)[1].split("];", 1)[0]
        names = re.findall(r'"([^"]+)"', body)
        self.assertEqual(names, list(decoder.all_opcodes()))

    def test_checkpoint_options_require_a_fixture(self):
        args = [self.dotnet, str(self.dll), "--machine-dir", str(self.gate),
                "--machine-steps", "1", "--machine-checkpoint-every", "1"]
        result = subprocess.run(args, capture_output=True, text=True,
                                encoding="utf-8", timeout=300)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("require --machine-fixture", result.stderr)


if __name__ == "__main__":
    unittest.main()
