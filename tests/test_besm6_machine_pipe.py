"""M4b2a machine-level pipeline selection test.

The real ``besm6_machine`` keeps the golden ``besm6_core`` as its default.  A
compile-time ``BESM6_PIPE_CORE`` define replaces it with the frozen
``besm6_cpu_top_pipe`` boundary, adapted onto the machine's old core handshake.

The existing ``besm6_machine_tb`` has three simulation-only hierarchical
references into the golden core (``dut.u_core.pvr_o``, ``.w_q`` and
``.retire_o``).  They are used only by ``+TRACE``/``+TRACEMEM`` diagnostics.  An
unmodified compile with the define therefore fails at elaboration; this test
records that exact mismatch and then compiles the same TB source with only those
three diagnostic references neutralised.  No functional TB behaviour changes.

Both builds run the existing smoke fixture.  The test compares the final
architectural state, retired count, terminal flags, character stream and the
full 32768-word RAM image produced by ``+DUMPMEM``.  The hello fixture is also
run to cover the external *64 print service.  Everything skips cleanly when
Icarus is not installed.
"""
from __future__ import annotations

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
FILELIST = RTL / "besm6_rtl.f"
MACHINE = RTL / "besm6_machine.sv"
MACHINE_TB = TB / "besm6_machine_tb.sv"

sys.path.insert(0, str(TOOLS))

import rtl_sim  # noqa: E402


# The only golden-core hierarchy references in besm6_machine_tb.sv.  They feed
# diagnostic trace capture, not the architectural machine outputs.
DIAGNOSTIC_REFS = {
    "dut.u_core.pvr_o": "1'b0",
    "dut.u_core.w_q": "24'd0",
    "dut.u_core.retire_o": "dut.u_cpu.commit_o",
}


def machine_sources(tb_path: Path) -> list[Path]:
    return rtl_sim.cpu_sources() + [
        TB / "besm6_ram.sv",
        TB / "besm6_media_mem_sim.sv",
        tb_path,
    ]


def compile_machine(iverilog: Path, out: Path, tb_path: Path,
                    pipe: bool) -> subprocess.CompletedProcess[str]:
    cmd = [
        str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD",
        "-s", "besm6_machine_tb", "-I", str(RTL), "-o", str(out),
        *map(str, machine_sources(tb_path)),
    ]
    if pipe:
        cmd.insert(2, "-DBESM6_PIPE_CORE")
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          timeout=300)


def run_machine(vvp: Path, image: Path, out: Path,
                plusargs: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(vvp), str(out), f"+MEM={image}", *plusargs],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
    )


def state_line(text: str, prefix: str) -> str:
    """Return a terminal state line with the cycle count masked out."""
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
    if not path.is_file():
        raise AssertionError(f"missing +DUMPMEM output: {path}")
    words = path.read_text(encoding="utf-8", errors="strict").splitlines()
    if len(words) < 32768:
        raise AssertionError(
            f"{path} has {len(words)} lines, expected at least 32768")
    return words


def pipeline_tb_text() -> str:
    text = MACHINE_TB.read_text(encoding="utf-8")
    for old, new in DIAGNOSTIC_REFS.items():
        assert old in text, f"missing expected diagnostic reference {old}"
        text = text.replace(old, new)
    return text


class MachinePipeSourceTests(unittest.TestCase):
    def test_pipeline_sources_are_in_the_filelist(self) -> None:
        filelist = FILELIST.read_text(encoding="utf-8")
        entries = [
            line.strip() for line in filelist.splitlines()
            if line.strip() and not line.strip().startswith("//")
        ]
        basenames = {Path(entry).name for entry in entries}
        self.assertIn("besm6_core_pipe.sv", basenames)
        self.assertIn("besm6_cpu_top_pipe.sv", basenames)

    def test_machine_switch_keeps_golden_as_default(self) -> None:
        source = MACHINE.read_text(encoding="utf-8")
        self.assertIn("`ifdef BESM6_PIPE_CORE", source)
        self.assertRegex(
            source,
            r"(?s)`ifdef\s+BESM6_PIPE_CORE.*?"
            r"besm6_cpu_top_pipe\s+u_cpu\s*\(",
        )
        self.assertRegex(
            source,
            r"(?s)`else\s+besm6_core\s+u_core\s*\(",
        )
        self.assertRegex(source, r"assign\s+ext_req_o\s*=\s*ext_req;")

    def test_existing_tb_has_the_known_golden_core_hierarchy_refs(self) -> None:
        tb = MACHINE_TB.read_text(encoding="utf-8")
        for ref in DIAGNOSTIC_REFS:
            self.assertIn(ref, tb)


class MachinePipeSimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = rtl_sim.locate_simulator()

    def test_pipeline_machine_matches_golden_state_and_memory(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN")
        iverilog, vvp = self.sim

        with tempfile.TemporaryDirectory(prefix="besm6_machine_pipe_") as tmp:
            tmpdir = Path(tmp)
            golden_vvp = tmpdir / "golden.vvp"
            pipe_vvp = tmpdir / "pipe.vvp"

            golden = compile_machine(iverilog, golden_vvp, MACHINE_TB, pipe=False)
            self.assertEqual(golden.returncode, 0,
                             golden.stdout + golden.stderr)

            # Record the exact reason the unmodified TB cannot use the define.
            raw_pipe = compile_machine(
                iverilog, tmpdir / "raw_pipe.vvp", MACHINE_TB, pipe=True)
            if raw_pipe.returncode == 0:
                pipe_tb = MACHINE_TB
            else:
                raw_text = raw_pipe.stdout + raw_pipe.stderr
                for ref in DIAGNOSTIC_REFS:
                    self.assertIn(ref, raw_text)
                pipe_tb = tmpdir / "besm6_machine_tb_pipe.sv"
                pipe_tb.write_text(pipeline_tb_text(), encoding="utf-8")

            pipe = compile_machine(iverilog, pipe_vvp, pipe_tb, pipe=True)
            self.assertEqual(pipe.returncode, 0, pipe.stdout + pipe.stderr)

            for fixture, expect, terminal in (
                ("smoke.mem", 2, "MACHINE_HALT"),
                ("hello.mem", 1, "MACHINE_HALT"),
            ):
                image = FIXTURES / fixture
                golden_run = run_machine(
                    vvp, image, golden_vvp, (f"+EXPECT={expect}",))
                pipe_run = run_machine(
                    vvp, image, pipe_vvp, (f"+EXPECT={expect}",))
                self.assertEqual(golden_run.returncode, 0,
                                 golden_run.stdout + golden_run.stderr)
                self.assertEqual(pipe_run.returncode, 0,
                                 pipe_run.stdout + pipe_run.stderr)
                self.assertIn("MACHINE_TB PASS", golden_run.stdout,
                              golden_run.stdout)
                self.assertIn("MACHINE_TB PASS", pipe_run.stdout,
                              pipe_run.stdout)
                self.assertNotIn("MACHINE_TB FAIL", pipe_run.stdout,
                                 pipe_run.stdout)
                self.assertEqual(chars_line(golden_run.stdout),
                                 chars_line(pipe_run.stdout))
                self.assertEqual(state_line(golden_run.stdout, terminal),
                                 state_line(pipe_run.stdout, terminal))

                golden_dump = tmpdir / f"golden_{fixture}.hex"
                pipe_dump = tmpdir / f"pipe_{fixture}.hex"
                golden_mem = run_machine(
                    vvp, image, golden_vvp,
                    ("+MAXRET=100", f"+DUMPMEM={golden_dump}"))
                pipe_mem = run_machine(
                    vvp, image, pipe_vvp,
                    ("+MAXRET=100", f"+DUMPMEM={pipe_dump}"))
                self.assertEqual(golden_mem.returncode, 0,
                                 golden_mem.stdout + golden_mem.stderr)
                self.assertEqual(pipe_mem.returncode, 0,
                                 pipe_mem.stdout + pipe_mem.stderr)
                self.assertEqual(
                    state_line(golden_mem.stdout, "RETIRE_STOP"),
                    state_line(pipe_mem.stdout, "RETIRE_STOP"))
                self.assertEqual(memory_words(golden_dump),
                                 memory_words(pipe_dump))


if __name__ == "__main__":
    unittest.main()
