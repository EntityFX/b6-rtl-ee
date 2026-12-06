"""Seeded-random lockstep test for the M3b2b pipeline.

The generator emits a deterministic sparse ``$readmemh`` image and the
lockstep TB runs it against the golden multi-cycle core.  Every sequence is
64 committed instructions; the test runs 100 different seeds.

Two variants are exercised:

  * IRQ injection: the first random half is a normal S50 service barrier and
    the TB raises a per-core interrupt on its request edge.  The delayed
    service means both cores accept the interrupt at that exact instruction
    and return through an IJ reg=3 handler at 0x1C0.
  * E67 debug + IRQ: the first random half is an E67 that arms a fetch watch
    on the next word (0x029) with the wrapper mirroring E67's EA into xfer.
    That fetch aborts without retire to 0x02A while the IRQ raised on the E67
    request is blocked and then retried; both cores also run the IRQ handler.

An M4a third run keeps the same generator but drives a deterministic mixed
1..5-cycle data-ready pattern, so every load and store exercises backpressure
and the store buffer's forwarding/tag path.  It is still 100 sequences x 64
retires.

The generated program uses only opcodes the pipeline claims to support,
including a controlled FPU and extracode service mix.  It keeps code and data
apart, constrains memory-writing instructions to the data window and
constrains branch targets to the code window.  Stack forms move M15 by at most
one per execution; M15 starts near the middle of the data window and at most
64 retires can move it, so stack traffic never reaches the code image.  The
program always ends in a code word whose left half consumes a pending ApplyC
and whose right half is a self-branch.
"""
from __future__ import annotations

from pathlib import Path
import random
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

SEQUENCES = 100
RETIRES = 64
SEED_BASE = 0

CODE_LO = 0x0020
CODE_WORDS = 128
TERM_WORD = CODE_LO + CODE_WORDS - 1
DATA_LO = 0x0800
DATA_HI = 0x0FFF
M15_INIT = 0x0A00
# IRQ vector/handler live outside the random code/data windows; the handler is
# a single IJ reg=3 (ReturnFromInterrupt via M27).
IRQ_VECTOR = 0x01C0
# E67 is injected as the first random half (word 0x28, left half), so the arm
# is reached on every seed.  It watches the next word and aborts that fetch to
# cont (the word after it).
DBG_E67_HALF = 16             # half index (even -> left half of word 0x28)
DBG_E67_WORD = CODE_LO + DBG_E67_HALF // 2
DBG_RESUME_WORD = DBG_E67_WORD + 1
DBG_CONT_WORD = DBG_E67_WORD + 2

# Supported M3b1 opcodes: ordinary M3a, the full FPU group, and the service
# forms E50-E57/E64.  STOP, supervisor/native dispatch and the halt/trap
# boundary are directed-only (a random halt would truncate the sequence).
OP = {
    "ATX": 0,
    "STX": 1,
    "XTS": 3,
    "A_PLUS_X": 4,
    "A_MINUS_X": 5,
    "X_MINUS_A": 6,
    "AMX": 7,
    "XTA": 8,
    "AAX": 9,
    "AEX": 10,
    "ARX": 11,
    "AVX": 12,
    "AOX": 13,
    "A_DIV_X": 14,
    "A_MUL_X": 15,
    "APX": 16,
    "AUX": 17,
    "ACX": 18,
    "ANX": 19,
    "E_PLUS_X": 20,
    "E_MINUS_X": 21,
    "ASX": 22,
    "XTR": 23,
    "RTE": 24,
    "YTA": 25,
    "E_PLUS_N": 28,
    "E_MINUS_N": 29,
    "ASN": 30,
    "NTR": 31,
    "ATI": 32,
    "STI": 33,
    "ITA": 34,
    "ITS": 35,
    "MTJ": 36,
    "J_PLUS_M": 37,
    "S50": 40,
    "S51": 41,
    "S52": 42,
    "S53": 43,
    "S54": 44,
    "S55": 45,
    "S56": 46,
    "S57": 47,
    "S64": 52,
    "UTC": 66,
    "WTC": 67,
    "VTM": 68,
    "UTM": 69,
    "UZA": 70,
    "U1A": 71,
    "UJ": 72,
    "VJM": 73,
    "VZM": 76,
    "V1M": 77,
    "S36": 78,
    "VLM": 79,
}

FPU_OPS = (
    "A_PLUS_X", "A_MINUS_X", "X_MINUS_A", "AMX", "ARX", "AVX",
    "A_DIV_X", "A_MUL_X", "APX", "AUX", "ACX", "ANX",
    "E_PLUS_X", "E_MINUS_X", "ASX", "RTE", "YTA",
    "E_PLUS_N", "E_MINUS_N", "ASN",
)
EXT_OPS = ("S50", "S51", "S52", "S53", "S54", "S55", "S56", "S57", "S64")

SUPPORTED = frozenset(OP.values())
BRANCH_OPS = (
    "UJ", "VJM", "VZM", "V1M", "S36", "VLM", "UZA", "U1A",
)
ALU_OPS = ("AAX", "AEX", "AOX")


def enc(op: int, reg: int, addr: int) -> int:
    """Encode one 24-bit half exactly like the lockstep TB."""
    if op < 64:
        return ((reg & 0xF) << 20) | ((op & 0x3F) << 12) | (addr & 0xFFF)
    lng = op - 64
    return ((reg & 0xF) << 20) | (1 << 19) | ((lng & 0xF) << 15) | (addr & 0x7FFF)


def _data_addr(rng: random.Random) -> int:
    return rng.randrange(DATA_LO, DATA_HI + 1)


def _code_target(rng: random.Random) -> int:
    return rng.randrange(CODE_LO, TERM_WORD + 1)


def _choose(
    rng: random.Random, prev_c_writer: bool, stack_budget: int
) -> tuple[int, int, int, bool, int]:
    """Return (opcode, reg, addr, is_c_writer, stack_delta)."""
    if prev_c_writer:
        kind = rng.choice(
            ("alu_safe", "load_safe", "xtr_safe", "ntr_safe",
             "vmove_safe", "ita_safe")
        )
        if kind == "alu_safe":
            return OP[rng.choice(ALU_OPS)], rng.randrange(0, 15), \
                rng.randrange(0, 0x1000), False, 0
        if kind == "load_safe":
            return OP["XTA"], rng.randrange(0, 15), \
                rng.randrange(0, 0x1000), False, 0
        if kind == "xtr_safe":
            return OP["XTR"], rng.randrange(0, 15), \
                rng.randrange(0, 0x1000), False, 0
        if kind == "ntr_safe":
            return OP["NTR"], 0, rng.randrange(0, 0x1000), False, 0
        if kind == "vmove_safe":
            return OP[rng.choice(("VTM", "UTM"))], rng.randrange(1, 15), \
                rng.randrange(0, 0x8000), False, 0
        return OP["ITA"], rng.randrange(0, 15), \
            rng.randrange(0, 0x1000), False, 0

    kinds = [
        "alu", "load", "store", "stack", "stack_atx", "predec",
        "mindex", "vmove", "xtr", "ntr", "ita", "branch", "cwrite",
        "fpu", "ext",
    ]
    weights = [10, 8, 6, 4, 2, 3, 6, 6, 5, 4, 5, 10, 5, 12, 8]
    if stack_budget <= 0:
        for index, name in enumerate(kinds):
            if name in ("stack", "stack_atx", "predec"):
                weights[index] = 0
    if sum(weights) == 0:
        return OP["VTM"], 0, 0, False, 0
    kind = rng.choices(kinds, weights=weights, k=1)[0]

    if kind == "alu":
        return OP[rng.choice(ALU_OPS)], rng.randrange(0, 15), \
            rng.randrange(0, 0x1000), False, 0
    if kind == "load":
        return OP["XTA"], rng.randrange(0, 15), \
            rng.randrange(0, 0x1000), False, 0
    if kind == "store":
        return OP["ATX"], 0, _data_addr(rng), False, 0
    if kind == "stack":
        name = rng.choice(("STX", "XTS", "ITS", "STI"))
        addr = _data_addr(rng)
        if name == "STI":
            addr = (addr & ~0xF) | rng.randrange(0, 15)
        return OP[name], 0, addr, False, 1
    if kind == "stack_atx":
        return OP["ATX"], 15, 0, False, 1
    if kind == "predec":
        return OP[rng.choice(ALU_OPS + ("XTA", "XTR"))], 15, 0, False, 1
    if kind == "mindex":
        name = rng.choice(("ATI", "MTJ", "J_PLUS_M"))
        addr = (rng.randrange(0, 0x1000) & ~0xF) | rng.randrange(0, 15)
        reg = 0 if name == "ATI" else rng.randrange(0, 15)
        return OP[name], reg, addr, False, 0
    if kind == "vmove":
        return OP[rng.choice(("VTM", "UTM"))], rng.randrange(1, 15), \
            rng.randrange(0, 0x8000), False, 0
    if kind == "xtr":
        return OP["XTR"], rng.randrange(0, 15), \
            rng.randrange(0, 0x1000), False, 0
    if kind == "ntr":
        return OP["NTR"], 0, rng.randrange(0, 0x1000), False, 0
    if kind == "ita":
        return OP["ITA"], rng.randrange(0, 15), \
            rng.randrange(0, 0x1000), False, 0
    if kind == "branch":
        # reg=0 means M0 (always zero): no M15 side effect, deterministic
        # conditions for the M-based branches, and target == address field.
        return OP[rng.choice(BRANCH_OPS)], 0, _code_target(rng), False, 0
    if kind == "fpu":
        # reg 0..14 avoids the stack pre-decrement form; the memory operand
        # may be any word (random data or code is equally deterministic).
        return OP[rng.choice(FPU_OPS)], rng.randrange(0, 15), \
            rng.randrange(0, 0x1000), False, 0
    if kind == "ext":
        # Service forms answer with fixed A/R in the lockstep TB; keep EA in
        # the data window so M14 stays a normal data address.
        return OP[rng.choice(EXT_OPS)], rng.randrange(0, 15), \
            _data_addr(rng), False, 0
    # C writer: the next instruction is forced into the C-safe subset above.
    if rng.random() < 0.5:
        return OP["UTC"], 0, rng.randrange(0, 0x1000), True, 0
    return OP["WTC"], 0, _data_addr(rng), True, 0


def generate_image(seed: int) -> dict[int, int]:
    """Return a deterministic sparse word image for one seed."""
    rng = random.Random(seed)
    halves: list[int] = []

    # Preamble: put the M registers in the data window.  VTM is long form, so
    # all 15-bit data addresses are reachable.
    halves.append(enc(OP["VTM"], 15, M15_INIT))
    for index in range(1, 15):
        halves.append(enc(OP["VTM"], index, DATA_LO + index * 8))
    halves.append(enc(OP["XTA"], 0, DATA_LO))

    stack_budget = 24
    prev_c_writer = False
    random_halves = 2 * (TERM_WORD - CODE_LO)
    while len(halves) < random_halves:
        op, reg, addr, is_c, stack_delta = _choose(
            rng, prev_c_writer, stack_budget
        )
        assert op in SUPPORTED, hex(op)
        halves.append(enc(op, reg, addr))
        prev_c_writer = is_c
        stack_budget -= stack_delta

    assert len(halves) == random_halves
    # Terminator: left half consumes any pending ApplyC (M0 write is ignored),
    # right half branches back to the left half of the same word.
    halves.append(enc(OP["VTM"], 0, 0))
    halves.append(enc(OP["UJ"], 0, TERM_WORD))
    assert len(halves) == 2 * CODE_WORDS

    image: dict[int, int] = {}
    for index, half in enumerate(halves):
        word = CODE_LO + index // 2
        if index % 2 == 0:
            image[word] = (half << 24) & 0xFFFFFFFFFFFF
        else:
            image[word] = (image[word] | half) & 0xFFFFFFFFFFFF

    for addr in range(DATA_LO, DATA_HI + 1):
        image[addr] = rng.getrandbits(48)
    # IRQ handler: left-half IJ reg=3 returns through M27/H saved on entry.
    image[IRQ_VECTOR] = (enc(74, 3, 0) << 24) & 0xFFFFFFFFFFFF
    return image


def generate_irq_image(seed: int) -> dict[int, int]:
    """Generate one seed with a deterministic IRQ barrier.

    The first random half (word 0x28 left) is forced to a normal S50 service
    request.  The TB delays its done and raises the interrupt on that request,
    so both cores accept the interrupt at exactly this instruction.
    """
    image = generate_image(seed)
    word = image[DBG_E67_WORD]
    word = word & 0x0000000000FFFFFF
    word |= (enc(40, 0, DATA_LO) << 24) & 0xFFFFFFFFFFFF
    image[DBG_E67_WORD] = word & 0xFFFFFFFFFF000000
    return image


def generate_debug_image(seed: int) -> dict[int, int]:
    """Generate one seed with a deterministic E67 arm/fetch-watch event.

    The E67 at word 0x28 arms a fetch watch on the next word (0x29) and takes
    its xfer branch there (the wrapper mirrors E67's EA into xfer).  That fetch
    aborts without retire and redirects to 0x2A, after which the random stream
    continues normally.  Both cores see the same arm fields and flow.
    """
    image = generate_image(seed)
    word = image[DBG_E67_WORD]
    # Force a left-half E67 at 0x28 and a harmless right-half filler.  The
    # Icarus preamble's last instruction (XTA) has already consumed ApplyC.
    word = word & 0x0000000000FFFFFF           # clear left half
    word |= (enc(55, 0, DBG_RESUME_WORD) << 24) & 0xFFFFFFFFFFFF
    image[DBG_E67_WORD] = word
    # The right half of the E67 word is skipped by ext_skip_half.
    image[DBG_E67_WORD] = (image[DBG_E67_WORD] & 0xFFFFFFFFFF000000)
    return image


def write_mem(path: Path, image: dict[int, int]) -> None:
    lines: list[str] = []
    lines.append(f"@{CODE_LO:04X}")
    for addr in range(CODE_LO, TERM_WORD + 1):
        lines.append(f"{image[addr]:012X}")
    lines.append(f"@{DATA_LO:04X}")
    for addr in range(DATA_LO, DATA_HI + 1):
        lines.append(f"{image[addr]:012X}")
    # The IRQ handler sits outside the code/data windows.
    lines.append(f"@{IRQ_VECTOR:04X}")
    lines.append(f"{image[IRQ_VECTOR]:012X}")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def locate_icarus() -> tuple[Path, Path] | None:
    sys.path.insert(0, str(TOOLS))
    try:
        import rtl_sim  # type: ignore
    except ImportError:  # pragma: no cover - broken repo layout
        return None
    return rtl_sim.locate_simulator()


class RandomLockstepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = locate_icarus()

    def test_seeded_random_lockstep(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_random_") as tmp:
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

            for offset in range(SEQUENCES):
                seed = SEED_BASE + offset
                image_path = Path(tmp) / f"seed_{seed:04d}.mem"
                write_mem(image_path, generate_irq_image(seed))
                run = subprocess.run(
                    [str(vvp), str(out), "+PROG=8", f"+SEED={seed}",
                     f"+RETIRES={RETIRES}",
                     f"+IMEM={image_path.as_posix()}",
                     "+IRQ_ON_EXT=1", f"+IRQ_VEC={IRQ_VECTOR}",
                     "+IRQ_EXT_PERIOD=4", "+IRQ_EXT_SKIP=0",
                     "+EXPECT_IRQ=1"],
                    cwd=ROOT, capture_output=True, text=True, timeout=60,
                )
                output = run.stdout + run.stderr
                if (run.returncode != 0 or "FIRST_DIVERGENCE" in output
                        or f"PIPE_LOCKSTEP PASS prog=8 seed={seed} "
                           f"retired={RETIRES}" not in output):
                    self.fail(f"random seed {seed} failed:\n{output}")

        print(
            f"RANDOM_LOCKSTEP PASS sequences={SEQUENCES} "
            f"retires={RETIRES} seeds={SEED_BASE}..{SEED_BASE + SEQUENCES - 1} "
            f"irq=1"
        )

    def test_seeded_random_debug_lockstep(self) -> None:
        """Seeded random with an E67 arm + fetch-watch abort and IRQ events."""
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_dbgrandom_") as tmp:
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

            for offset in range(SEQUENCES):
                seed = SEED_BASE + offset
                image_path = Path(tmp) / f"seed_{seed:04d}.mem"
                write_mem(image_path, generate_debug_image(seed))
                run = subprocess.run(
                    [str(vvp), str(out), "+PROG=8", f"+SEED={seed}",
                     f"+RETIRES={RETIRES}",
                     f"+IMEM={image_path.as_posix()}",
                     "+DBG_XFER_FROM_EA=1", f"+DBG_WATCH={DBG_RESUME_WORD}",
                     f"+DBG_CONT={DBG_CONT_WORD}", "+DBG_MODE=0",
                     "+EXPECT_DBG=1",
                     "+IRQ_ON_EXT=1", f"+IRQ_VEC={IRQ_VECTOR}",
                     "+IRQ_EXT_PERIOD=4", "+IRQ_EXT_SKIP=0",
                     "+EXPECT_IRQ=1"],
                    cwd=ROOT, capture_output=True, text=True, timeout=60,
                )
                output = run.stdout + run.stderr
                if (run.returncode != 0 or "FIRST_DIVERGENCE" in output
                        or f"PIPE_LOCKSTEP PASS prog=8 seed={seed} "
                           f"retired={RETIRES}" not in output):
                    self.fail(
                        f"debug random seed {seed} failed:\n{output}"
                    )

        print(
            f"RANDOM_DEBUG_LOCKSTEP PASS sequences={SEQUENCES} "
            f"retires={RETIRES} seeds={SEED_BASE}..{SEED_BASE + SEQUENCES - 1} "
            f"e67_watch=0x{DBG_RESUME_WORD:03X} irq=1"
        )

    def test_seeded_random_ready_jitter_lockstep(self) -> None:
        """Seeded random with mixed 1..5-cycle data-ready backpressure."""
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_readyrandom_") as tmp:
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

            for offset in range(SEQUENCES):
                seed = SEED_BASE + offset
                image_path = Path(tmp) / f"seed_{seed:04d}.mem"
                write_mem(image_path, generate_image(seed))
                run = subprocess.run(
                    [str(vvp), str(out), "+PROG=8", f"+SEED={seed}",
                     f"+RETIRES={RETIRES}",
                     f"+IMEM={image_path.as_posix()}",
                     "+READY_MODE=6", f"+READY_SEED={seed}"],
                    cwd=ROOT, capture_output=True, text=True, timeout=90,
                )
                output = run.stdout + run.stderr
                if (run.returncode != 0 or "FIRST_DIVERGENCE" in output
                        or f"PIPE_LOCKSTEP PASS prog=8 seed={seed} "
                           f"retired={RETIRES}" not in output):
                    self.fail(
                        f"ready-jitter random seed {seed} failed:\n{output}"
                    )

        print(
            f"RANDOM_READY_LOCKSTEP PASS sequences={SEQUENCES} "
            f"retires={RETIRES} seeds={SEED_BASE}..{SEED_BASE + SEQUENCES - 1} "
            f"ready=mode6"
        )


class GeneratorTests(unittest.TestCase):
    def test_same_seed_is_deterministic(self) -> None:
        self.assertEqual(generate_image(1234), generate_image(1234))

    def test_code_region_encodes_only_supported_opcodes(self) -> None:
        image = generate_image(7)
        for word_addr in range(CODE_LO, TERM_WORD + 1):
            word = image[word_addr]
            for op in (word >> 24, word & 0xFFFFFF):
                opcode = ((op >> 12) & 0x3F) if (op & 0x80000) == 0 \
                    else (64 + ((op >> 15) & 0xF))
                self.assertIn(opcode, SUPPORTED, (word_addr, hex(op)))

    def test_generated_seeds_cover_whole_supported_isa(self) -> None:
        seen: set[int] = set()
        for seed in range(SEQUENCES):
            image = generate_image(seed)
            for word_addr in range(CODE_LO, TERM_WORD + 1):
                word = image[word_addr]
                for op in (word >> 24, word & 0xFFFFFF):
                    opcode = ((op >> 12) & 0x3F) if (op & 0x80000) == 0 \
                        else (64 + ((op >> 15) & 0xF))
                    seen.add(opcode)
        self.assertEqual(seen, set(SUPPORTED))


if __name__ == "__main__":
    unittest.main()
