"""Contract tests for the CSharpBridge native hardware mode.

The bridge's default output remains the functional hosted reference.  The
``--native-hardware`` option instead selects the C# reference's native
supervisor owner (``MachineJobConfiguration.CreateMachine(Hardware)`` via
``HardwareSupervisorDefaults``) and runs the loaded job with
``MachineCore.RunInstructions``.  These tests check the exported contract and
never synthesize memory words or output.

The MONSYS test is deliberately a blocker-aware contract: the current reference
reaches the native *70 vector and then cannot make progress because the
hosted-only MONSYS disk/drum mapping is not attached to ``SupervisorIoController``.
A future reference fix may make ``result.success`` true; both outcomes are
accepted, but a false OS-boot claim is not.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "tools" / "CSharpBridge" / "bin" / "Release" / "net8.0" / "CSharpBridge.dll"
REFERENCE = Path(os.environ.get("BESM6_REFERENCE", r"C:\projects\besm6.net"))
MONSYS_JOB = ROOT / "examples" / "assem.dub"

# Octal raw word: left-half STOP (0x0D8000 << 24).  This is a test program for
# the native runner, not a captured or invented guest memory image.
RAW_STOP_WORD = "`330000000000000"


def find_dotnet() -> str | None:
    return shutil.which("dotnet")


def load_json_records(path: Path) -> list[dict]:
    """Decode concatenated, indented JSON objects from the typed trace."""
    text = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    records: list[dict] = []
    index = 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text):
            return records
        record, index = decoder.raw_decode(text, index)
        records.append(record)


def bridge_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in (
        "BESM6_EXECUTION_MODEL",
        "BESM6_MONBOOT_ONLY",
        "BESM6_TYPED_TRACE",
        "BESM6_TYPED_TRACE_FROM",
        "BESM6_TYPED_OPCODE",
        "BESM6_DEBUG_TRACE",
    ):
        env.pop(name, None)
    return env


class NativeBridgeContractTests(unittest.TestCase):
    def require_bridge(self) -> None:
        if find_dotnet() is None:
            self.skipTest("dotnet not found")
        if not BRIDGE.is_file():
            self.skipTest("build tools/CSharpBridge -c Release first")
        if not (REFERENCE / "tapes").is_dir():
            self.skipTest(f"C# reference repository not found at {REFERENCE}")

    def run_bridge(self, job: Path, limit: int, *, native: bool,
                   trace: bool = True) -> tuple[Path, Path, Path, subprocess.CompletedProcess]:
        work = tempfile.TemporaryDirectory(prefix="csharpbridge_native_")
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        output = base / "fixture"
        trace_path = base / "typed.jsonl"
        env = bridge_env()
        if trace:
            env["BESM6_TYPED_TRACE"] = str(trace_path)
        command = [find_dotnet() or "dotnet", str(BRIDGE), str(REFERENCE),
                   str(job), str(output), str(limit)]
        if native:
            command.append("--native-hardware")
        completed = subprocess.run(command, cwd=ROOT, env=env,
                                   capture_output=True, text=True, timeout=180)
        return base, output, trace_path, completed

    def write_raw_job(self, base: Path) -> Path:
        job = base / "raw-stop.dub"
        job.write_text(
            "*name native-raw-stop\n"
            f"{RAW_STOP_WORD}\n"
            "*execute\n"
            "*end file\n",
            encoding="ascii",
        )
        return job

    def read_reference(self, output: Path) -> tuple[dict, dict]:
        fixture = json.loads((output / "fixture.json").read_text(encoding="utf-8"))
        reference = json.loads((output / "reference.json").read_text(encoding="utf-8"))
        return fixture, reference

    def test_hosted_mode_is_unchanged(self):
        self.require_bridge()
        work = tempfile.TemporaryDirectory(prefix="csharpbridge_hosted_")
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        job = self.write_raw_job(base)
        output = base / "fixture"
        env = bridge_env()
        completed = subprocess.run(
            [find_dotnet() or "dotnet", str(BRIDGE), str(REFERENCE),
             str(job), str(output), "10"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        fixture, reference = self.read_reference(output)
        self.assertEqual(reference["mode"], "csharp-functional-hosted-reference")
        self.assertNotIn("executionModel", fixture)
        self.assertFalse(reference["hardwareOsBootProven"])

    def test_native_raw_program_stops_and_exports_raw50_trace(self):
        self.require_bridge()
        work = tempfile.TemporaryDirectory(prefix="csharpbridge_native_raw_")
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        job = self.write_raw_job(base)
        output = base / "fixture"
        env = bridge_env()
        trace_path = base / "typed.jsonl"
        env["BESM6_TYPED_TRACE"] = str(trace_path)
        completed = subprocess.run(
            [find_dotnet() or "dotnet", str(BRIDGE), str(REFERENCE),
             str(job), str(output), "10", "--native-hardware"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        fixture, reference = self.read_reference(output)

        self.assertEqual(reference["mode"], "csharp-native-hardware-reference")
        self.assertEqual(reference["executionModel"], "hardware")
        self.assertEqual(reference["loadKind"], "raw-program")
        self.assertTrue(reference["result"]["success"])
        self.assertTrue(reference["result"]["stopped"])
        self.assertEqual(reference["result"]["instructions"], 1)
        self.assertEqual(reference["result"]["k"], 512)
        self.assertFalse(reference["hardwareOsBootProven"])
        self.assertFalse(reference["nativeMonsysPathSelected"])
        self.assertFalse(reference["nativeMonsysCompleted"])

        self.assertEqual(fixture["executionModel"], "hardware")
        self.assertTrue(fixture["nativeHardware"])
        self.assertEqual(fixture["physicalControlBits"],
                         "bits49-48-preserved-in-initial-memory-raw50")
        physical = fixture["physicalMemory"]
        self.assertEqual(physical["format"], "word50-be8")
        self.assertEqual(physical["words"], 32768)
        raw = (output / physical["file"]).read_bytes()
        self.assertEqual(len(raw), 32768 * 8)

        machine = json.loads((output / "machine.json").read_text(encoding="utf-8"))
        self.assertEqual(machine["executionModel"], "hardware")
        self.assertEqual(machine["memoryConfiguration"], "classical32k")
        self.assertEqual(machine["entryAddress"], 512)
        self.assertTrue(any(word["address"] == 512 for word in machine["memoryWords"]))
        self.assertTrue(all(0 <= word["raw50"] < (1 << 50)
                            for word in machine["memoryWords"]))

        records = load_json_records(trace_path)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["sequence"], 0)
        self.assertEqual(records[0]["before"]["k"], 512)
        self.assertEqual(records[0]["after"]["k"], 512)
        self.assertIn("m", records[0]["after"])
        self.assertEqual(reference["io"]["consoleByteCount"], 0)
        self.assertEqual(reference["io"]["serialByteCount"], 0)

    def test_native_monsys_contract_does_not_claim_a_false_boot(self):
        self.require_bridge()
        if not MONSYS_JOB.is_file():
            self.skipTest(f"MONSYS job not found: {MONSYS_JOB}")
        if not (REFERENCE / "tapes" / "monsys.9").is_file():
            self.skipTest("reference tapes/monsys.9 is missing")

        base, output, trace_path, completed = self.run_bridge(
            MONSYS_JOB, 2000, native=True)
        # Limit exceeded is expected while the native media path is blocked;
        # a future successful STOP must also be accepted.
        self.assertIn(completed.returncode, (0, 2), completed.stderr + completed.stdout)
        fixture, reference = self.read_reference(output)

        self.assertEqual(reference["mode"], "csharp-native-hardware-reference")
        self.assertEqual(reference["executionModel"], "hardware")
        self.assertEqual(reference["loadKind"], "hosted-monsys-bootstrap")
        self.assertTrue(reference["nativeMonsysPathSelected"])
        self.assertFalse(reference["hardwareOsBootProven"])
        result = reference["result"]
        if result["success"]:
            self.assertTrue(result["stopped"])
            self.assertTrue(reference["nativeMonsysCompleted"])
        else:
            self.assertFalse(reference["nativeMonsysCompleted"])
            self.assertTrue(result["limitExceeded"] or result["errorMessage"])
            self.assertLess(result["instructions"], 2000)

        machine = json.loads((output / "machine.json").read_text(encoding="utf-8"))
        self.assertEqual(machine["controlFlags"], 1027)  # 0o2003 = 0x403
        self.assertEqual(machine["entryAddress"], 1032)  # MONSYS bootstrap K
        self.assertTrue(all(0 <= word["raw50"] < (1 << 50)
                            for word in machine["memoryWords"]))

        records = load_json_records(trace_path)
        self.assertGreater(len(records), 0)
        self.assertEqual([record["sequence"] for record in records],
                         list(range(len(records))))
        self.assertLessEqual(len(records), max(result["instructions"], 1))
        self.assertEqual(reference["io"]["consoleByteCount"], len(
            (output / "console.bin").read_bytes()))
        self.assertEqual(reference["io"]["serialByteCount"], len(
            (output / "serial.bin").read_bytes()))


if __name__ == "__main__":
    unittest.main()
