"""M3b2b directed lockstep test for the four-stage pipeline core.

Compiles sv/tb/besm6_core_pipe_lockstep_tb.sv together with the golden
besm6_core and the pipeline RTL, then runs the directed programs: ordinary
ISA/stack/C/ApplyC/store-to-fetch (M3a), the floating-point group, the
extracode service boundary and halt/trap cases (M3b1), the M3b2a
STOP/clear/completion/fault, supervisor return, native vector, intercept and
opcode cases, and the M3b2b IRQ entry/return, blocked IRQ, debug
fetch/load/store watch, abort-without-retire, dbg_hold_c_active and
debug/IRQ priority cases.  Precise fetch/data faults are checked on the
pipeline alone because the golden core has no per-instruction fault tag.

M4a adds programs 37-39: store-buffer forwarding with same-slot address
conflicts and the zero operand, stack traffic under a fixed 5-cycle ready
delay, and self-modifying stores under mixed ready jitter.  The TB drives a
ready/valid data port instead of tying ready high.

M4b2c adds program 40: a right-half S70 whose service rewrites the following
code words (the ``examples/b/hello.dub`` stale-prefetch shape), followed by a
long-opcode WTC.  It fails without the pipeline fetch flush and passes with it.

The retimed-FPU step adds programs 41-49: back-to-back slow FPU operations,
dependent FPU results, FPU busy with load/store/stack traffic, FPU busy with
IRQ/debug/fault/completion/clear, and divide/pack/unpack/count/anx edge cases.
They also prove the unit really entered its multi-cycle busy path.

A pure-Python negative control corrupts one snapshot field and proves that
tools/pipeline_lockstep_compare.py rejects it.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

sys.path.insert(0, str(TOOLS))

import pipeline_lockstep_compare as plc  # noqa: E402


SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_fetch_fifo.sv",
    RTL / "besm6_pipe_if.sv",
    RTL / "besm6_pipe_hazard.sv",
    RTL / "besm6_core.sv",
    RTL / "besm6_core_pipe.sv",
    TB / "besm6_core_pipe_lockstep_tb.sv",
]

RETIRES = 160
# 1: ALU/register, 2: memory, 3: branch/H, 4: stack forms + second M port,
# 5: C/ApplyC (including branch targets), 6: self-modifying ATX store,
# 7: remaining ordinary ISA, 9: self-modifying stack store,
# 10: floating-point group + A/Y/R dependencies,
# 11: extracode E50-E56/E57/E64 service + M14,
# 12: left-half ext_skip_half, 13: S74 halt, 14: reserved E60 trap,
# 15: service-reported E70 trap, 16: service-reported E71 halt,
# 17: E20 guest vector transfer;
# 18: STOP/halt, 19: supervisor entry + IJ reg=2 return,
# 20: native profile E63/*20 vectors and returns,
# 21: E75-armed div-zero intercept, 22: E75-armed overflow intercept,
# 23: environment fault hold, 24: completion_held, 25: clear_i,
# 26: MOD/EXT/S33/S46/S47 entry + return,
# 27/28: precise fetch/data fault self-checks (pipeline-only).
# 29: IRQ entry (H=0) + IJ reg=3 return, 30: IRQ entry (H=1) via service
# barrier, 31: IRQ blocked at the E67 arm and retried, 32: fetch watch,
# 33: load watch, 34: store watch, 35: dbg_hold_c_active,
# 36: debug abort over pending IRQ + retry.
# 37: store-buffer forwarding / slot conflicts / zero operand under mixed
# ready, 38: stack forms under a fixed 5-cycle ready delay,
# 39: self-modifying stores under mixed ready.
# 40: right-half S70 service that writes the following code words (hello.dub
#     shape); stale prefetch must be discarded.
# 90: SIMH interrupt-entry arithmetic (XTA 6; ASN 103; AAX 754; ATX 2114;
#     AOX 4021; ATX 1516) -> A=0o10 and 0o1516=0o2013.
# 91: WTC with a zero operand clears ApplyC but leaves C unchanged.
# 92: WTC (MOD) installs C/ApplyC; the next AAX must use field+C.
# 94: the OS 0o1414 interrupt-entry block with M15=0o37; Mem[0o2064] has a
#     nonzero 0o4036 mask, so 0o1415 falls through and 0o1416..0o1420 store
#     0o1516=0o2013 (and 0o2114=0o10).  The real handler reaches this only
#     after the channel/cause dispatcher selects 0o37 (see the catch-point
#     notes in docs/os-dubna-native-soc.md).
PROGRAM_RETIRES = {
    1: 160, 2: 160, 3: 160, 4: 160, 5: 160, 6: 160, 7: 160, 9: 160,
    10: 160, 11: 160, 12: 160, 17: 160, 23: 160, 24: 160,
    13: 3, 14: 3, 15: 3, 16: 3, 18: 3,
    19: 12, 20: 16, 21: 12, 22: 12, 25: 20, 26: 24,
    29: 20, 30: 20, 31: 20, 32: 20, 33: 20, 34: 20, 35: 20, 36: 20,
    37: 20, 38: 20, 39: 20, 40: 24,
    # Native 033 left-half command: the right-half VTM must still execute.
    50: 8,
    90: 8, 91: 8, 92: 8, 94: 20,
}
PROGRAMS = tuple(PROGRAM_RETIRES)

# Retimed-FPU directed programs.  Each entry is (prog, retires, extra plusargs).
RETIMED_FPU_PROGRAMS = (
    (41, 40, ()),                       # back-to-back slow FPU chain
    (42, 40, ()),                       # dependent result -> A/Y/M/store
    (43, 40, ()),                       # FPU busy + load/store/stack
    (43, 40, ("+READY_MODE=6", "+READY_SEED=1")),
    (44, 30, ()),                       # FPU busy + IRQ from boot
    (45, 30, ()),                       # FPU busy + E67 fetch watch
    (46, 40, ()),                       # FPU busy + environment fault hold
    (47, 40, ()),                       # FPU busy + completion hold
    (48, 20, ("+CLEAR_CYCLE=20",)),     # clear while DIV is in flight
    (49, 40, ()),                       # divide/pack edge cases
)


def locate_icarus() -> tuple[Path, Path] | None:
    try:
        import rtl_sim  # type: ignore
    except ImportError:  # pragma: no cover - only when the repo layout is broken
        return None
    return rtl_sim.locate_simulator()


def snapshot(retired: int = 17) -> dict:
    """Plausible architectural image, independent of any simulation."""
    m_flat = 0
    for index in range(1, 16):
        m_flat |= (0x200 + index) << ((index - 1) * 15)
    return {
        "retired": retired,
        "k": 0o2010,
        "h": 1,
        "a": 0x0123456789AB,
        "y": 0x0FEDCBA98765,
        "r": 0b100100,
        "c": 0x1234,
        "c_active": 0,
        "m": [0] + [0x200 + index for index in range(1, 16)],
        "trap": 0,
        "unsupported": 0,
        "halted": 0,
    }


class LockstepTbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = locate_icarus()

    def _compile(self, out: Path) -> None:
        iverilog, _ = self.sim
        compile_cmd = [
            str(iverilog), "-g2012", "-s", "besm6_core_pipe_lockstep_tb",
            "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
        ]
        compiled = subprocess.run(
            compile_cmd, cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)

    def test_precise_fetch_and_data_fault_paths(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        _, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_fault_") as tmp:
            out = Path(tmp) / "besm6_core_pipe_lockstep_tb.vvp"
            self._compile(out)
            for program in (27, 28):
                run = subprocess.run(
                    [str(vvp), str(out), f"+PROG={program}", "+RETIRES=4"],
                    cwd=ROOT, capture_output=True, text=True, timeout=60,
                )
                output = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, output)
                self.assertIn(
                    f"PIPE_FAULT PASS prog={program} retired=4", run.stdout,
                    output,
                )
                self.assertNotIn("FIRST_DIVERGENCE", output)

    def test_ready_delay_patterns(self) -> None:
        """M4a: always-ready, fixed 1..5 delays and mixed jitter."""
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        _, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_ready_") as tmp:
            out = Path(tmp) / "besm6_core_pipe_lockstep_tb.vvp"
            self._compile(out)
            for mode in range(8):
                run = subprocess.run(
                    [str(vvp), str(out), "+PROG=37", "+RETIRES=20",
                     f"+READY_MODE={mode}", f"+READY_SEED={mode}"],
                    cwd=ROOT, capture_output=True, text=True, timeout=120,
                )
                output = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, output)
                self.assertIn(
                    "PIPE_LOCKSTEP PASS prog=37 retired=20", run.stdout, output,
                )
                self.assertNotIn("FIRST_DIVERGENCE", output)

    def test_directed_programs_pass(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_lockstep_") as tmp:
            out = Path(tmp) / "besm6_core_pipe_lockstep_tb.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-s", "besm6_core_pipe_lockstep_tb",
                "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
            ]
            compiled = subprocess.run(
                compile_cmd, cwd=ROOT, capture_output=True, text=True,
                timeout=60,
            )
            self.assertEqual(
                compiled.returncode, 0, compiled.stdout + compiled.stderr
            )
            for program in PROGRAMS:
                retires = PROGRAM_RETIRES[program]
                run = subprocess.run(
                    [str(vvp), str(out), f"+PROG={program}",
                     f"+RETIRES={retires}"],
                    cwd=ROOT, capture_output=True, text=True, timeout=60,
                )
                output = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, output)
                expected = (
                    f"PIPE_NATIVE_HALF PASS retired={retires}"
                    if program == 50
                    else f"PIPE_LOCKSTEP PASS prog={program} retired={retires}"
                )
                self.assertIn(expected, run.stdout, output)
                self.assertNotIn("FIRST_DIVERGENCE", output)
                self.assertNotIn(": FAIL", output)

    def test_retimed_fpu_programs_pass(self) -> None:
        """Programs 41-49: multi-cycle FPU busy/edge integration."""
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_fpu_") as tmp:
            out = Path(tmp) / "besm6_core_pipe_lockstep_tb.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-s", "besm6_core_pipe_lockstep_tb",
                "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
            ]
            compiled = subprocess.run(
                compile_cmd, cwd=ROOT, capture_output=True, text=True,
                timeout=90,
            )
            self.assertEqual(
                compiled.returncode, 0, compiled.stdout + compiled.stderr
            )
            for program, retires, extra in RETIMED_FPU_PROGRAMS:
                run = subprocess.run(
                    [str(vvp), str(out), f"+PROG={program}",
                     f"+RETIRES={retires}", *extra],
                    cwd=ROOT, capture_output=True, text=True, timeout=120,
                )
                output = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, output)
                self.assertIn(
                    f"PIPE_LOCKSTEP PASS prog={program} retired={retires}",
                    run.stdout, output,
                )
                self.assertNotIn("FIRST_DIVERGENCE", output)

        print(
            "RETIMED_FPU_LOCKSTEP PASS programs=41..49 "
            "busy=div/pack/unpack/count/anx irq/dbg/fault/clear/edges=1"
        )


class NegativeControlTests(unittest.TestCase):
    def test_clean_snapshot_passes(self) -> None:
        self.assertEqual(plc.diff_snapshots(snapshot(), snapshot()), [])

    def test_corrupted_field_is_rejected(self) -> None:
        golden = snapshot()
        candidate = dict(golden)
        candidate["m"] = list(golden["m"])
        candidate["m"][5] ^= 0x0040
        diffs = plc.diff_snapshots(golden, candidate)
        self.assertTrue(any(diff.startswith("M5:") for diff in diffs), diffs)

        with self.assertRaises(plc.LockstepMismatch):
            plc.LockstepComparator().observe(golden, candidate)

    def test_single_field_corruption_each_kind(self) -> None:
        golden = snapshot()
        for field in ("k", "h", "a", "y", "r", "c", "c_active"):
            candidate = dict(golden)
            candidate[field] = golden[field] ^ 1
            diffs = plc.diff_snapshots(golden, candidate)
            self.assertTrue(
                any(diff.startswith(field + ":") for diff in diffs),
                (field, diffs),
            )


if __name__ == "__main__":
    unittest.main()
