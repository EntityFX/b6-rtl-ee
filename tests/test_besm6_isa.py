"""Targeted BESM-6 CPU ISA checks for the hand-written RTL.

Two independent comparisons:

* floating block: generated Icarus vectors against ``chips/floating.py`` for
  every implemented floating operation;
* instruction path: programs run on ``besm6_core`` + RAM and compared with the
  ``chips/machine_core.py`` block-machine oracle (A/Y/R/M/memory).

Plus the existing machine-level smoke/hello fixtures and a conservative
Dhrystone diagnostic run that only records the first blocker.

These are functional simulations.  They do not prove synthesis, timing, OS boot
or a verified Dhrystone result.
"""
from __future__ import annotations

import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "tools"))

from floating import (  # noqa: E402
    BITS40, BITS41, MASK48, R_ADD, R_LOG, R_MULT, SATURATE, FloatingAlu,
    besm6_count_ones, besm6_highest_bit, cyclic_add, is_logical, pack,
    set_mode, unpack,
)

CPU_FILES = [
    "besm6_pkg.sv", "besm6_decoder.sv", "besm6_alu.sv",
    "besm6_address_unit.sv", "besm6_memory_if.sv", "besm6_control.sv",
    "besm6_arch_regs.sv", "besm6_extracode.sv", "besm6_core.sv",
]

REQUIRED_OPCODES = [
    "OP_STX", "OP_XTS", "OP_ITA", "OP_ITS", "OP_STI",
    "OP_A_PLUS_X", "OP_A_MINUS_X", "OP_X_MINUS_A", "OP_AMX",
    "OP_A_MUL_X", "OP_A_DIV_X", "OP_AVX", "OP_ARX", "OP_AUX",
    "OP_APX", "OP_ACX", "OP_ANX", "OP_E_PLUS_X", "OP_E_MINUS_X",
    "OP_E_PLUS_N", "OP_E_MINUS_N", "OP_ASX", "OP_ASN",
    "OP_RTE", "OP_YTA",
]

SHORT = [
    "atx", "stx", "mod", "xts", "a+x", "a-x", "x-a", "amx",
    "xta", "aax", "aex", "arx", "avx", "aox", "a/x", "a*x",
    "apx", "aux", "acx", "anx", "e+x", "e-x", "asx", "xtr",
    "rte", "yta", "ext", "*33", "e+n", "e-n", "asn", "ntr",
    "ati", "sti", "ita", "its", "mtj", "j+m", "*46", "*47",
    "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57",
    "*60", "*61", "*62", "*63", "*64", "*65", "*66", "*67",
    "*70", "*71", "*72", "*73", "*74", "*75", "*76", "*77",
]
LONG = [
    "*20", "*21", "utc", "wtc", "vtm", "utm", "uza", "u1a",
    "uj", "vjm", "ij", "stop", "vzm", "v1m", "*36", "vlm",
]
SHORT_INDEX = {name: index for index, name in enumerate(SHORT)}
LONG_INDEX = {name: index for index, name in enumerate(LONG)}


def find_iverilog() -> tuple[Path, Path] | None:
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def short_half(mnemonic: str, addr: int = 0, reg: int = 0) -> int:
    half = (reg & 0xF) << 20
    half |= (SHORT_INDEX[mnemonic] & 0x3F) << 12
    half |= addr & 0xFFF
    if addr & 0x7000:
        half |= 1 << 18
    return half


def long_half(mnemonic: str, addr: int = 0, reg: int = 0) -> int:
    return ((1 << 19) | ((reg & 0xF) << 20) |
            ((LONG_INDEX[mnemonic] & 0xF) << 15) | (addr & 0x7FFF))


def pack_halves(halves: list[int]) -> list[int]:
    halves = list(halves)
    if len(halves) % 2:
        halves.append(long_half("stop"))
    return [(halves[i] << 24) | halves[i + 1]
            for i in range(0, len(halves), 2)]


def write_mem_image(path: Path, words: dict[int, int]) -> None:
    lines = []
    for addr in sorted(words):
        lines.append("@%06x" % addr)
        lines.append("%012x" % words[addr])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_isa_state(out: str) -> tuple[dict[str, int], dict[int, int]]:
    state: dict[str, int] = {}
    memory: dict[int, int] = {}
    for line in out.splitlines():
        if line.startswith("ISA_STATE"):
            for item in line.split()[1:]:
                key, value = item.split("=")
                if key in ("A", "Y", "R", "C", "EA", "M14", "M15", "K"):
                    state[key] = int(value, 16)
                else:
                    state[key] = int(value)
        elif line.startswith("ISA_MEM"):
            for item in line.split():
                key, value = item.split("=")
                memory[int(key[7:], 8)] = int(value, 16)
        elif line.startswith("ISA_M"):
            for item in line.split():
                key, value = item.split("=")
                suffix = key[5:]
                if key.startswith("ISA_M") and suffix.isdigit():
                    state["M" + suffix] = int(value, 8)
    return state, memory


# ---------------------------------------------------------------------------
# Floating oracle
# ---------------------------------------------------------------------------
FLOAT_ALU = FloatingAlu()
FPU_VECTORS = [
    ("ADD", 0), ("SUB", 1), ("REVSUB", 2), ("AMX", 3), ("MUL", 4),
    ("DIV", 5), ("EXP_MEM_ADD", 6), ("EXP_MEM_SUB", 7),
    ("EXP_IMM_ADD", 8), ("EXP_IMM_SUB", 9), ("CHSIGN", 10),
    ("SHIFT_MEM", 11), ("SHIFT_IMM", 12), ("PACK", 13), ("UNPACK", 14),
    ("CYCLIC", 15), ("COUNT", 16), ("ANX", 17), ("YTA", 18), ("RTE", 19),
]


def float_expect(op: int, acc: int, val: int, r: int, prev_y: int,
                 imm: int) -> tuple[int, int, int]:
    if op == 0:
        res = FLOAT_ALU.add(acc, val, r=r, prev_y=prev_y)
    elif op == 1:
        res = FLOAT_ALU.sub(acc, val, r=r, prev_y=prev_y)
    elif op == 2:
        res = FLOAT_ALU.revsub(acc, val, r=r, prev_y=prev_y)
    elif op == 3:
        res = FLOAT_ALU.add(acc, val, negate_a=True, negate_val=True,
                            r=r, prev_y=prev_y)
    elif op == 4:
        res = FLOAT_ALU.multiply(acc, val, r=r, prev_y=prev_y)
    elif op == 5:
        res = FLOAT_ALU.divide(acc, val, r=r, prev_y=prev_y)
    elif op == 6:
        res = FLOAT_ALU.add_exponent(acc, ((val >> 41) & 0x7F) - 64,
                                     r=r, prev_y=prev_y)
    elif op == 7:
        res = FLOAT_ALU.add_exponent(acc, 64 - ((val >> 41) & 0x7F),
                                     r=r, prev_y=prev_y)
    elif op == 8:
        res = FLOAT_ALU.add_exponent(acc, (imm & 0x7F) - 64,
                                     r=r, prev_y=prev_y)
    elif op == 9:
        res = FLOAT_ALU.add_exponent(acc, 64 - (imm & 0x7F),
                                     r=r, prev_y=prev_y)
    elif op == 10:
        res = FLOAT_ALU.change_sign(acc, (val >> 40) & 1, r=r, prev_y=prev_y)
    elif op == 11:
        a, y = FLOAT_ALU.shift(acc, prev_y, ((val >> 41) & 0x7F) - 64)
        return a, y, 0
    elif op == 12:
        a, y = FLOAT_ALU.shift(acc, prev_y, (imm & 0x7F) - 64)
        return a, y, 0
    elif op == 13:
        return pack(acc, val), 0, 0
    elif op == 14:
        return unpack(acc, val), 0, 0
    elif op == 15:
        return cyclic_add(acc, val), 0, 0
    elif op == 16:
        return cyclic_add(besm6_count_ones(acc), val), 0, 0
    elif op == 17:
        if acc != 0:
            bit = besm6_highest_bit(acc)
            a, y = FLOAT_ALU.shift(acc, prev_y, 48 - bit)
            return cyclic_add(bit, val), y, 0
        return cyclic_add(0, val), 0, 0
    elif op == 18:
        if is_logical(r):
            return prev_y, prev_y, 0
        a = (acc & ~BITS41) | (prev_y & BITS40)
        res = FLOAT_ALU.add_exponent(a, (imm & 0x7F) - 64,
                                     r=r, prev_y=prev_y)
        return ((SATURATE if res.overflow else res.a), prev_y,
                1 if res.overflow else 0)
    elif op == 19:
        return ((r & imm & 0x7F) << 41) & MASK48, prev_y, 0
    else:
        raise AssertionError(op)
    return ((SATURATE if res.overflow else res.a), res.y,
            1 if res.overflow else 0)


def make_float_vectors(count_per_op: int = 40) -> list[tuple[int, int, int, int, int, int, int, int, int]]:
    rng = random.Random(0xB356)
    vectors = []
    for _, op in FPU_VECTORS:
        for _ in range(count_per_op):
            kinds = rng.randrange(8)
            if kinds == 0:
                acc = 0
            elif kinds == 1:
                acc = SATURATE
            elif kinds == 2:
                acc = rng.getrandbits(48)
            elif kinds == 3:
                acc = (rng.randrange(128) << 41) | rng.getrandbits(41)
            elif kinds == 4:
                acc = (rng.randrange(1, 128) << 41) | 0x1FFFFFFFFFF
            elif kinds == 5:
                acc = (64 << 41) | rng.getrandbits(40)
            else:
                acc = rng.getrandbits(48)
            val = rng.getrandbits(48) if (rng.randrange(3) == 0) else rng.getrandbits(48)
            r = rng.getrandbits(6)
            prev_y = rng.getrandbits(48)
            imm = rng.getrandbits(15)
            a, y, ovf = float_expect(op, acc, val, r, prev_y, imm)
            if ovf:
                a = SATURATE
            vectors.append((op, acc, val, r, prev_y, imm, a, y, ovf))
    return vectors


def make_float_tb(vectors) -> str:
    lines = [
        "module besm6_fpu_vec_tb;",
        "  import besm6_fpu_pkg::*;",
        "  integer errors;",
        "  logic [96:0] rr;",
        "  logic [96:0] expected;",
        "  initial begin",
        "    errors = 0;",
    ]
    for op, acc, val, r, prev_y, imm, a, y, ovf in vectors:
        packed = ((ovf & 1) << 96) | ((y & MASK48) << 48) | (a & MASK48)
        lines.append(
            f"    rr = fpu_exec(5'd{op}, 48'h{acc:012x}, 48'h{val:012x}, "
            f"6'h{r:02x}, 48'h{prev_y:012x}, 15'h{imm:04x});")
        lines.append(f"    expected = 97'h{packed:x};")
        lines.append(
            "    if (rr !== expected) begin errors = errors + 1; "
            "if (errors < 20) $display(\"FPU_MISMATCH op=%0d a=%012h b=%012h "
            "r=%02h y0=%012h imm=%04h got=%024h exp=%024h\", "
            f"5'd{op}, 48'h{acc:012x}, 48'h{val:012x}, 6'h{r:02x}, "
            f"48'h{prev_y:012x}, 15'h{imm:04x}, rr, expected); end")
    lines += [
        f"    $display(\"FPU_VEC n={len(vectors)} errors=%0d\", errors);",
        "    $finish;",
        "  end",
        "endmodule",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Instruction-level oracle programs
# ---------------------------------------------------------------------------
VA = 0x112233445566
VB = 0x4AABBCCDDEEF
VC = 0x49ABCDEF0123

PRELUDE = [
    short_half("xta", 0o1004),   # A <- Y value
    short_half("ntr", 0),        # R = 0 (UZA then falls through)
    long_half("uza", 0),         # Y <- A, no branch in mode 0
    short_half("xta", 0o1005),   # A <- first operand
]


def isa_scenarios() -> list[tuple[str, list[int], dict[int, int]]]:
    cases = []

    def add(name, halves, init):
        cases.append((name, pack_halves(halves), init))

    add("stx", [long_half("vtm", 0o1010, 15), short_half("xta", 0o1004),
                short_half("stx", 0o1006), long_half("stop")],
        {0o1004: VA, 0o1007: VB})
    add("xts", [long_half("vtm", 0o1010, 15), short_half("xta", 0o1004),
                short_half("xts", 0o1005), long_half("stop")],
        {0o1004: VA, 0o1005: VB})
    add("its", [long_half("vtm", 0o1010, 15), long_half("vtm", 0o1234, 2),
                short_half("xta", 0o1004), short_half("its", 0o1002),
                long_half("stop")], {0o1004: VA})
    add("ita", [long_half("vtm", 0o1234, 3), short_half("xta", 0o1004),
                short_half("ita", 0o1003), long_half("stop")],
        {0o1004: VA})
    add("sti", [long_half("vtm", 0o1010, 15), short_half("xta", 0o1004),
                short_half("sti", 0o1004), long_half("stop")],
        {0o1004: VA, 0o1007: VB})
    add("sti15", [long_half("vtm", 0o1010, 15), short_half("xta", 0o1004),
                  short_half("sti", 0o1017), long_half("stop")],
        {0o1004: 0o1020, 0o1020: VB})
    add("predec", [long_half("vtm", 0o1010, 15), short_half("xta", 0, 15),
                   long_half("stop")], {0o1007: VB})

    for name in ("a+x", "a-x", "x-a", "amx", "a*x", "a/x", "e+x", "e-x",
                 "avx", "asx", "apx", "aux", "acx", "anx", "arx",
                 "aax", "aex", "aox"):
        add(name, PRELUDE + [short_half(name, 0o1006), long_half("stop")],
            {0o1004: VA, 0o1005: VB, 0o1006: VC})
    for name, imm in (("e+n", 0x1234), ("e-n", 0x1234), ("asn", 0x1234)):
        add(name, PRELUDE + [short_half(name, imm), long_half("stop")],
            {0o1004: VA, 0o1005: VB})
    for name, imm in (("rte", 0x0033), ("yta", 0x0020)):
        add(name, PRELUDE + [short_half("ntr", 0x0031),
                             short_half(name, imm), long_half("stop")],
            {0o1004: VA, 0o1005: VB})

    # Exact reference word at K=0o2015: VLM 2014(1) followed by ITA 17.
    # M1=0 is the post-*70 fall-through condition, so VLM does not branch and
    # the ITA (the reference's next blocker) executes.
    add("ref_word_2015", [
        long_half("vtm", 0o2222, 15),
        long_half("vlm", 0o2014, 1),
        short_half("ita", 0o17),
        long_half("stop"),
    ], {})
    return cases


def run_oracle(program_words, init, boot=0o2000):
    from machine_core import BlockMachine
    machine = BlockMachine(hardware_blocks=False, floating_add=True)
    for addr, value in init.items():
        machine.memory.write_math(addr, value)
    machine.load_words(program_words, base=boot)
    machine.run(max_steps=20000)
    state = {"A": machine.a.value, "Y": machine.y.value, "R": machine.mode}
    for index in range(1, 16):
        state[f"M{index}"] = machine.address.get_m(index)
    memory = {addr: machine.memory.read_math(addr)
              for addr in range(0o1000, 0o1040)}
    return state, memory


class TestBesm6Isa(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()
        cls.decoder = (RTL / "besm6_decoder.sv").read_text(encoding="utf-8")
        cls.fpu = (RTL / "besm6_fpu.sv").read_text(encoding="utf-8")
        cls.core = (RTL / "besm6_core.sv").read_text(encoding="utf-8")

    def require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")

    def compile(self, top: str, extra: list[Path], out_name: str) -> Path:
        iverilog, _ = self.sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_isa_"))
        out = tmp / out_name
        sources = [RTL / name for name in CPU_FILES] + extra
        cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
               "-o", str(out), *map(str, sources)]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return out

    def run_vvp(self, vvp_file: Path, *args: str) -> str:
        _, vvp = self.sim
        result = subprocess.run([str(vvp), str(vvp_file), *args],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_decoder_no_longer_traps_implemented_commands(self):
        self.assertNotIn("trap_o = 1'b1", self.decoder)
        self.assertIn("unsupported_o = 1'b1", self.decoder)
        self.assertIn("valid_o = 1'b0", self.decoder)
        for opcode in REQUIRED_OPCODES:
            self.assertIn(opcode, self.decoder, opcode)
        # The floating arithmetic itself is a CPU block, not an extracode
        # service include.
        for forbidden in ("besm6_math", "besm6_print", "besm6_media",
                          "besm6_xc_wrapper", "HostedMath", "block_io"):
            self.assertNotIn(forbidden, self.fpu)
            self.assertNotIn(forbidden, self.core)

    def test_floating_block_matches_python_oracle(self):
        self.require_sim()
        vectors = make_float_vectors()
        tb = Path(tempfile.mkdtemp(prefix="besm6_fpu_tb_")) / "fpu_vec_tb.sv"
        tb.write_text(make_float_tb(vectors), encoding="utf-8")
        iverilog, _ = self.sim
        vvp_file = tb.with_suffix(".vvp")
        cmd = [str(iverilog), "-g2012", "-s", "besm6_fpu_vec_tb", "-I",
               str(RTL), "-o", str(vvp_file), str(RTL / "besm6_fpu.sv"),
               str(tb)]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        out = self.run_vvp(vvp_file)
        self.assertIn(f"FPU_VEC n={len(vectors)} errors=0", out)

    def test_instruction_programs_match_block_machine(self):
        self.require_sim()
        tb = self.compile("besm6_isa_tb",
                          [TB / "besm6_ram.sv", TB / "besm6_isa_tb.sv"],
                          "isa.vvp")
        boot = 0o2000
        for name, words, init in isa_scenarios():
            memory = dict(init)
            for index, word in enumerate(words):
                memory[boot + index] = word
            image = Path(tempfile.mkdtemp(prefix="besm6_isa_mem_")) / "p.mem"
            write_mem_image(image, memory)
            out = self.run_vvp(
                tb, f"+MEM={image}", f"+BOOTK={boot}",
                f"+MEMBASE={0o1000}", "+MEMCOUNT=64")
            state, observed_memory = parse_isa_state(out)
            self.assertIn("ISA_STATE", out, out)
            self.assertEqual(state.get("halted"), 1, f"{name}: {out}")
            self.assertEqual(state.get("trap"), 0, f"{name}: {out}")
            self.assertEqual(state.get("unsupported"), 0, f"{name}: {out}")

            oracle_state, oracle_memory = run_oracle(words, init, boot)
            for key in ("A", "Y", "R"):
                self.assertEqual(state.get(key), oracle_state[key],
                                 f"{name}: {key} differs\n{out}")
            for index in range(1, 16):
                key = f"M{index}"
                self.assertEqual(state.get(key), oracle_state[key],
                                 f"{name}: {key} differs\n{out}")
            for addr in range(0o1000, 0o1040):
                self.assertEqual(observed_memory.get(addr), oracle_memory[addr],
                                 f"{name}: MEM{addr:o} differs\n{out}")

    def test_reference_blocker_word_matches_fixture(self):
        # K=0o2015 holds VLM 2014(1) in the left half and ITA 17 in the right
        # half.  M1=0 is the post-*70 fall-through condition.
        word = ((long_half("vlm", 0o2014, 1) << 24) |
                short_half("ita", 0o17))
        self.assertEqual(word, 0x1F840C02200F)
        memory_bin = (ROOT / "reports" /
                      "csharp-dhrystone-reference-200-20261129" /
                      "initial-memory.bin")
        if not memory_bin.is_file():
            self.skipTest("Dhrystone C# fixture is not present")
        data = memory_bin.read_bytes()
        fixture_word = int.from_bytes(data[0o2015 * 6:0o2016 * 6], "big")
        self.assertEqual(fixture_word, word)

    def test_machine_smoke_and_hello_do_not_regress(self):
        self.require_sim()
        iverilog, _ = self.sim
        f_list = (RTL / "besm6_rtl.f").read_text(encoding="utf-8")
        sources = [RTL / line.strip() for line in f_list.splitlines()
                   if line.strip() and not line.strip().startswith("//")]
        sources += [TB / "besm6_ram.sv", TB / "besm6_machine_tb.sv"]
        tmp = Path(tempfile.mkdtemp(prefix="besm6_machine_"))
        vvp_file = tmp / "machine.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_machine_tb", "-I",
               str(RTL), "-o", str(vvp_file), *map(str, sources)]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for fixture, expect, fragments in (
            ("smoke.mem", 2, ("MACHINE_TB PASS", "A=123456789abc")),
            ("hello.mem", 1, ("MACHINE_TB PASS", "MACHINE_CHARS n=3 2d 42 fe")),
        ):
            out = self.run_vvp(vvp_file, f"+MEM=sv/tb/fixtures/{fixture}",
                               f"+EXPECT={expect}")
            for fragment in fragments:
                self.assertIn(fragment, out, out)

    def test_dhrystone_fixture_records_first_blocker(self):
        fixture_dir = ROOT / "reports" / "csharp-dhrystone-reference-200-20261129"
        memory_bin = fixture_dir / "initial-memory.bin"
        if not memory_bin.is_file():
            self.skipTest("Dhrystone C# fixture is not present")
        self.require_sim()
        data = memory_bin.read_bytes()
        self.assertEqual(len(data) % 6, 0)
        words = {index: int.from_bytes(data[index * 6:(index + 1) * 6], "big")
                 for index in range(len(data) // 6)}
        image = Path(tempfile.mkdtemp(prefix="besm6_dhry_")) / "initial.mem"
        write_mem_image(image, words)

        # Compile the existing machine harness unchanged.
        iverilog, _ = self.sim
        f_list = (RTL / "besm6_rtl.f").read_text(encoding="utf-8")
        sources = [RTL / line.strip() for line in f_list.splitlines()
                   if line.strip() and not line.strip().startswith("//")]
        sources += [TB / "besm6_ram.sv", TB / "besm6_machine_tb.sv"]
        tmp = Path(tempfile.mkdtemp(prefix="besm6_dhry_build_"))
        vvp_file = tmp / "machine.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_machine_tb", "-I",
               str(RTL), "-o", str(vvp_file), *map(str, sources)]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        # Fixture k=1032 (0o2010), H=0.  This run is a diagnostic: a blocker is
        # expected until the guest *70/media path and guest OS exist.
        out = self.run_vvp(vvp_file, f"+MEM={image}", "+EXPECT=3",
                           "+BOOTK=1032", "+MAXC=200000")
        self.assertRegex(out, r"DHRYSTONE_(HALT|BLOCKER|TIMEOUT)")
        self.assertNotIn("MACHINE_TB PASS", out)
        self.assertNotIn("verified", out.lower())


if __name__ == "__main__":
    unittest.main()
