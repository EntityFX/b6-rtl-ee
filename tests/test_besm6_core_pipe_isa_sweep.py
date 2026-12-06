"""Deterministic opcode sweep for the M3b2b pipeline core.

Every canonical BESM-6 opcode (0..79) gets a small self-contained image and is
run through the same golden-vs-pipeline lockstep testbench used by the M3a/M3b1
directed programs.  The external service model is unchanged: E50-E57/E64/
E61/E63/E65/E72/E73/E75-E77 return fixed A/R, E60/E62/E66 trap locally, E70
reports a service trap, E71 a service halt, E74/STOP halt.

E67 (debug-watch arm) is covered as of M3b2b: the TB presents a harmless watch
(0x7FFE) and the E67 xfer branch continues at the 0x70 self-loop.  All 80
canonical opcodes are exercised.

The supervisor/native forms enter their 0x140+opcode / 0x170 / 0x171 vectors
and loop there; ordinary service forms use the external model.  Terminal
opcodes stop after 7 retires (six prefix instructions + the terminal
instruction); all others run 16 retires in a deterministic self-loop.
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

# Canonical opcode indices from sv/rtl/common/besm6_pkg.sv.
OP_ATX = 0
OP_STX = 1
OP_MOD = 2
OP_XTS = 3
OP_XTA = 8
OP_NTR = 31
OP_ATI = 32
OP_STI = 33
OP_ITA = 34
OP_ITS = 35
OP_MTJ = 36
OP_J_PLUS_M = 37
OP_S46 = 38
OP_S47 = 39
OP_S60 = 48
OP_S62 = 50
OP_S63 = 51
OP_S66 = 54
OP_S67 = 55
OP_S70 = 56
OP_S71 = 57
OP_S74 = 60
OP_S20 = 64
OP_S21 = 65
OP_UTC = 66
OP_WTC = 67
OP_VTM = 68
OP_UTM = 69
OP_UJ = 72
OP_IJ = 74
OP_STOP = 75

VEC_BASE = 0x140
LOOP = 0x0070
PREFIX_WORDS = (0x0020, 0x0021, 0x0022)
OP_WORD = 0x0023
DATA_ADDR = 0x0100

# Opcodes that terminate the run immediately after retiring.
TERMINAL = {OP_S60, OP_S62, OP_S66, OP_S70, OP_S71, OP_S74, OP_STOP}
TERMINAL_RETIRES = 7
RUN_RETIRES = 16

# M3b2b covers all canonical opcodes.  E67 (55) is now exercised: it arms a
# harmless fetch watch (TB default watch 0x7FFE) and takes the xfer branch to
# the self-loop, with the same arm presented to the golden core.
EXCLUDED: set[int] = set()


def enc(op: int, reg: int, addr: int) -> int:
    """Encode one 24-bit half exactly like the lockstep TB."""
    if op < 64:
        return ((reg & 0xF) << 20) | ((op & 0x3F) << 12) | (addr & 0xFFF)
    lng = op - 64
    return ((reg & 0xF) << 20) | (1 << 19) | ((lng & 0xF) << 15) | (addr & 0x7FFF)


def _operand(op: int) -> tuple[int, int]:
    """Choose a safe (register, address-field) pair for one opcode."""
    if op in (OP_ATX, OP_XTA, OP_STX, OP_XTS, OP_ITS, OP_STI, OP_ITA):
        return 0, DATA_ADDR
    if op == OP_UTC or op == OP_WTC:
        # Keep C zero so the following self-branch is not C-modified.
        return 0, 0
    if op in (OP_VTM, OP_UTM):
        return 3, 0x0300
    if op in (OP_ATI, OP_MTJ, OP_J_PLUS_M):
        return 0, 0x0001
    if op in (OP_UJ, 76, 77, 78, 79):
        return 0, LOOP
    if op == OP_IJ:
        return 0, 0
    if op in (OP_MOD, 26, 27, OP_S46, OP_S47):
        return 0, 0
    if op in (OP_S20, OP_S21):
        return 0, 0
    return 0, DATA_ADDR


def vector_for(op: int) -> int | None:
    """Return the guest vector for a supervisor/native transfer, if any."""
    if op == OP_S20:
        return 0x170
    if op == OP_S21:
        return 0x171
    if op in (OP_MOD, 26, 27, OP_S46, OP_S47, OP_IJ):
        return VEC_BASE + op
    if op == OP_S63:
        return VEC_BASE + op
    return None


def needs_native_vector(op: int) -> bool:
    # Ordinary E63 only vectors when the native profile (ext_vector_i) is on.
    return op == OP_S63


def build_image(op: int) -> dict[int, int]:
    reg, addr = _operand(op)
    halves: list[int] = [
        enc(OP_VTM, 15, 0x0300),
        enc(OP_VTM, 1, 0x0000),
        enc(OP_VTM, 2, 0x0001),
        enc(OP_NTR, 0, 0x0000),
        enc(OP_XTA, 0, DATA_ADDR),
        enc(OP_VTM, 0, 0x0000),
        enc(op, reg, addr),
        enc(OP_UJ, 0, LOOP),
    ]
    image: dict[int, int] = {}
    half_index = 0
    for half in halves:
        word = PREFIX_WORDS[0] + half_index // 2
        if half_index % 2 == 0:
            image[word] = (half << 24) & 0xFFFFFFFFFFFF
        else:
            image[word] = (image[word] | half) & 0xFFFFFFFFFFFF
        half_index += 1

    # Deterministic self-loops and vector handlers.
    image[LOOP] = (enc(OP_UJ, 0, LOOP) << 24) | enc(OP_VTM, 0, 0)
    vec = vector_for(op)
    if vec is not None:
        image[vec] = (enc(OP_UJ, 0, LOOP) << 24) | enc(OP_VTM, 0, 0)
    image[0x014A] = (enc(OP_UJ, 0, LOOP) << 24) | enc(OP_VTM, 0, 0)
    image[0x0170] = (enc(OP_UJ, 0, LOOP) << 24) | enc(OP_VTM, 0, 0)
    image[0x0171] = (enc(OP_UJ, 0, LOOP) << 24) | enc(OP_VTM, 0, 0)
    image[DATA_ADDR] = 0x000000000001
    image[DATA_ADDR + 1] = 0x000000000002
    image[0x02FF] = 0
    image[0x0300] = 0
    return image


def write_mem(path: Path, image: dict[int, int]) -> None:
    lines = [f"@{LOOP:04X}", f"{image[LOOP]:012X}"]
    lines.append(f"@{PREFIX_WORDS[0]:04X}")
    for word in range(PREFIX_WORDS[0], OP_WORD + 1):
        lines.append(f"{image.get(word, 0):012X}")
    for word in sorted(image):
        if word < PREFIX_WORDS[0] or word > OP_WORD:
            lines.append(f"@{word:04X}")
            lines.append(f"{image[word]:012X}")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def locate_icarus() -> tuple[Path, Path] | None:
    sys.path.insert(0, str(TOOLS))
    try:
        import rtl_sim  # type: ignore
    except ImportError:  # pragma: no cover - broken repo layout
        return None
    return rtl_sim.locate_simulator()


class OpcodeSweepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = locate_icarus()

    def test_all_canonical_opcodes_lockstep(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        covered: list[int] = []
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_sweep_") as tmp:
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

            for op in range(80):
                if op in EXCLUDED:
                    continue
                image_path = Path(tmp) / f"op_{op:02d}.mem"
                write_mem(image_path, build_image(op))
                retires = TERMINAL_RETIRES if op in TERMINAL else RUN_RETIRES
                cmd = [str(vvp), str(out), "+PROG=8", f"+RETIRES={retires}",
                       f"+IMEM={image_path.as_posix()}"]
                if needs_native_vector(op):
                    cmd.append("+EXTVEC=1")
                run = subprocess.run(
                    cmd, cwd=ROOT, capture_output=True, text=True, timeout=60,
                )
                output = run.stdout + run.stderr
                if (run.returncode != 0 or "FIRST_DIVERGENCE" in output
                        or f"PIPE_LOCKSTEP PASS prog=8 seed=0 retired={retires}"
                        not in output):
                    self.fail(f"opcode {op} failed:\n{output}")
                covered.append(op)

        self.assertEqual(len(covered), 80, covered)
        self.assertEqual(EXCLUDED, set())
        print(
            f"ISA_SWEEP PASS opcodes={len(covered)}/80 "
            f"excluded={sorted(EXCLUDED)} retires=16/7"
        )


if __name__ == "__main__":
    unittest.main()
