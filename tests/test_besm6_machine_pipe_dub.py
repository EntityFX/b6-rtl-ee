"""M4b2b: real ``.dub`` jobs through the pipeline machine.

The machine testbench now selects its trace hooks with ``BESM6_PIPE_CORE``
instead of unconditionally reaching into the golden ``u_core`` hierarchy.  The
first two tests check that source contract and compile/run the *unmodified*
testbench with the define.  The smoke and hello fixtures are compared against
the golden default build (state, chars, full 32768-word image).

The end-to-end ``.dub`` runs are opt-in because a single program takes minutes
under Icarus.  Set ``BESM6_PIPE_DUB=1`` to run ``examples/assem.dub`` and
``BESM6_PIPE_DUB_HELLO=1`` to run ``examples/b/hello.dub`` through
``tools/dub_regression.py --pipe-core``.  They skip cleanly when Icarus, the C#
bridge or the C# reference repository is unavailable.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
FIXTURES = TB / "fixtures"
MACHINE_TB = TB / "besm6_machine_tb.sv"
DUB_RUNNER = TOOLS / "dub_regression.py"
RTL_RUNNER = TOOLS / "rtl_sim.py"
CSHARP_EXE = (TOOLS / "CSharpBridge" / "bin" / "Release" / "net8.0"
              / "CSharpBridge.exe")

sys.path.insert(0, str(TOOLS))

import rtl_sim  # noqa: E402


def machine_sources() -> list[Path]:
    return rtl_sim.cpu_sources() + [
        TB / "besm6_ram.sv",
        TB / "besm6_media_mem_sim.sv",
        MACHINE_TB,
    ]


def compile_machine(iverilog: Path, out: Path, pipe: bool):
    cmd = [str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD"]
    if pipe:
        cmd.append("-DBESM6_PIPE_CORE")
    cmd += ["-s", "besm6_machine_tb", "-I", str(RTL), "-o", str(out),
            *map(str, machine_sources())]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          timeout=600)


def run_machine(vvp: Path, vvp_file: Path, image: Path, expect: int,
                extra: tuple[str, ...] = ()):
    return subprocess.run(
        [str(vvp), str(vvp_file), f"+MEM={image}", f"+EXPECT={expect}",
         *extra],
        cwd=ROOT, capture_output=True, text=True, timeout=900)


def line_with(text: str, prefix: str) -> str:
    for line in text.splitlines():
        if line.startswith(prefix):
            return re.sub(r"\bcycles=\d+", "cycles=*", line)
    raise AssertionError(f"missing {prefix} line in:\n{text}")


def chars_line(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("MACHINE_CHARS"):
            return line
    raise AssertionError(f"missing MACHINE_CHARS line in:\n{text}")


def memory_words(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="strict").splitlines()
    return [line for line in text if line and not line.startswith("//")]


class MachinePipeDubSourceTests(unittest.TestCase):
    def test_tb_trace_hooks_are_ifdef_switched(self) -> None:
        source = MACHINE_TB.read_text(encoding="utf-8")
        self.assertIn("`ifdef BESM6_PIPE_CORE", source)
        self.assertIn("dut.u_cpu.commit_o", source)
        # The golden hierarchy names appear only in the `else branch.
        golden = source.split("`else", 1)[1].split("`endif", 1)[0]
        for name in ("dut.u_core.pvr_o", "dut.u_core.w_q",
                     "dut.u_core.retire_o"):
            self.assertIn(name, golden)

    def test_runner_exposes_pipe_flag(self) -> None:
        for script in (RTL_RUNNER, DUB_RUNNER):
            text = script.read_text(encoding="utf-8")
            self.assertIn('"--pipe-core"', text)
            self.assertIn('"--define"', text)
            self.assertIn("BESM6_PIPE_CORE", text)


class MachinePipeCompileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = rtl_sim.locate_simulator()

    def test_unmodified_tb_compiles_with_pipe_define(self) -> None:
        if self.sim is None:
            self.skipTest("iverilog/vvp not found; set IVERILOG_BIN")
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_dub_") as tmp:
            tmpdir = Path(tmp)
            golden_vvp = tmpdir / "golden.vvp"
            pipe_vvp = tmpdir / "pipe.vvp"
            golden = compile_machine(iverilog, golden_vvp, pipe=False)
            self.assertEqual(golden.returncode, 0,
                             golden.stdout + golden.stderr)
            pipe = compile_machine(iverilog, pipe_vvp, pipe=True)
            self.assertEqual(pipe.returncode, 0, pipe.stdout + pipe.stderr)

            for fixture, expect in (("smoke.mem", 2), ("hello.mem", 1)):
                image = FIXTURES / fixture
                g = run_machine(vvp, golden_vvp, image, expect)
                p = run_machine(vvp, pipe_vvp, image, expect)
                self.assertEqual(g.returncode, 0, g.stdout + g.stderr)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("MACHINE_TB PASS", p.stdout, p.stdout)
                self.assertEqual(chars_line(g.stdout), chars_line(p.stdout))
                self.assertEqual(line_with(g.stdout, "MACHINE_HALT"),
                                 line_with(p.stdout, "MACHINE_HALT"))

                gdump = tmpdir / f"g_{fixture}.hex"
                pdump = tmpdir / f"p_{fixture}.hex"
                gm = run_machine(vvp, golden_vvp, image, expect,
                                 ("+MAXRET=100", f"+DUMPMEM={gdump}"))
                pm = run_machine(vvp, pipe_vvp, image, expect,
                                 ("+MAXRET=100", f"+DUMPMEM={pdump}"))
                self.assertEqual(gm.returncode, 0, gm.stdout + gm.stderr)
                self.assertEqual(pm.returncode, 0, pm.stdout + pm.stderr)
                self.assertEqual(line_with(gm.stdout, "RETIRE_STOP"),
                                 line_with(pm.stdout, "RETIRE_STOP"))
                self.assertEqual(memory_words(gdump), memory_words(pdump))


class MachinePipeDubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = rtl_sim.locate_simulator()

    def _require_dub_tools(self) -> None:
        if self.sim is None:
            self.skipTest("iverilog/vvp not found; set IVERILOG_BIN")
        if not CSHARP_EXE.is_file():
            self.skipTest("CSharpBridge.exe is not built")
        if not (ROOT.parent / "besm6.net" / "tapes").is_dir():
            self.skipTest("C# reference repository besm6.net is not present")

    def _run_job(self, job: str, run_id: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_dub_run_") as tmp:
            out_root = Path(tmp)
            cmd = [
                sys.executable, "-X", "utf8", str(DUB_RUNNER),
                "--out-root", str(out_root), "--run-id", run_id,
                "--only", job, "--pipe-core",
                "--instr-limit", "8000000", "--maxc", "40000000",
                "--sim-timeout", "5400",
            ]
            run = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                 text=True, timeout=7200)
            summary = json.loads(
                (out_root / run_id / "summary.json").read_text(
                    encoding="utf-8"))
            self.assertIsNotNone(summary["jobs"], run.stdout + run.stderr)
            return summary

    def test_assem_dub_pipe(self) -> None:
        if os.environ.get("BESM6_PIPE_DUB") != "1":
            self.skipTest("set BESM6_PIPE_DUB=1 for the long assem .dub run")
        self._require_dub_tools()
        summary = self._run_job("examples/assem.dub", "assem-pipe")
        self.assertEqual(summary["counts"], {"PASS": 1}, json.dumps(
            summary, indent=2)[:4000])
        job = summary["jobs"][0]
        self.assertTrue(all(job["checks"].get(k) for k in
                            ("stop", "state", "memory", "output")))
        self.assertGreater(job["cycles"], 0)
        self.assertGreater(job["retired"], 0)

    def test_b_hello_dub_pipe(self) -> None:
        if os.environ.get("BESM6_PIPE_DUB_HELLO") != "1":
            self.skipTest("set BESM6_PIPE_DUB_HELLO=1 for the long b/hello "
                          ".dub run")
        self._require_dub_tools()
        summary = self._run_job("examples/b/hello.dub", "b-hello-pipe")
        self.assertEqual(summary["counts"], {"PASS": 1}, json.dumps(
            summary, indent=2)[:4000])
        job = summary["jobs"][0]
        self.assertTrue(all(job["checks"].get(k) for k in
                            ("stop", "state", "memory", "output")))
        self.assertGreater(job["cycles"], 0)
        self.assertGreater(job["retired"], 0)


if __name__ == "__main__":
    unittest.main()
