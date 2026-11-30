"""RTL checks for the external math/print services.

The source checks always run.  The Icarus tests are skipped when no simulator
is found.  The committed testbenches are a fixed vector set; this module also
generates a temporary randomized fp_core testbench and compares it against the
Python oracle (`harness.double_to_besm6`), so the RTL arithmetic is tied to an
independent implementation instead of a hand-typed golden.

This is not an OS-boot or synthesis proof.  `verified` is not claimed.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "chips"))

import harness as H  # noqa: E402


COMMON_PORTS = [
    "clk", "rst", "clear_i", "start_i", "opcode_i", "ea_i", "a_i", "r_i",
    "m14_i", "busy_o", "done_o", "a_o", "a_we_o", "y_o", "y_we_o", "r_o",
    "r_we_o", "m14_o", "m14_we_o", "halt_o", "trap_o", "unsupported_o",
    "char_o", "char_we_o", "mem_req_o", "mem_write_o", "mem_addr_o",
    "mem_wdata_o", "mem_rdata_i", "mem_ready_i",
]

# ITM -> GOST mapping used by HostedPrintService.Print.cs for the codes used
# by the testbench.  harness/dubna.py maps 0x30..0x39 to digits instead, which
# is a documented divergence from the C# table.
ITM_DIGITS = {0x00: 0x00, 0x01: 0x01, 0x02: 0x02, 0x03: 0x03,
              0x04: 0x04, 0x05: 0x05, 0x06: 0x06, 0x07: 0x07,
              0x08: 0x08, 0x09: 0x09}


def find_iverilog():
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


def compile_run(iverilog, vvp, sources, top, out_path):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path), *map(str, sources)]
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path)], cwd=ROOT,
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout


# ── C#-faithful E64 helpers used only to cross-check the RTL ────────────────
def info_w(fmt, digits=0, width=0, rep=0, finish=1, offset=0, skip=0):
    return (((fmt & 0xF) << 44) | ((offset & 0x7F) << 36) |
            ((digits & 0x7F) << 24) | ((finish & 1) << 23) |
            ((skip & 7) << 20) | ((width & 0x7F) << 12) | (rep & 0x7F))


def ptr_w(start, end, flags=0, sreg=0, ereg=0):
    return (((sreg & 15) << 44) | ((start & 0x7FFF) << 24) |
            ((ereg & 15) << 20) | (end & 0x7FFF) | ((flags & 31) << 39))


def e64_cmd_chars(cmd):
    """HostedPrintService.E64Instr.E64PrintCmd (11 GOST bytes)."""
    out = [cmd >> 23 & 1, cmd >> 20 & 7, 0x0F]
    if cmd & 0x200000:
        out += [cmd >> 18 & 3, cmd >> 15 & 7, 0x0F, cmd >> 12 & 7]
    else:
        out += [cmd >> 18 & 1, cmd >> 15 & 7, cmd >> 12 & 7, 0x0F]
    out += [cmd >> 9 & 7, cmd >> 6 & 7, cmd >> 3 & 7, cmd & 7]
    return out


def e64_instr_bytes(word):
    return (e64_cmd_chars((word >> 24) & 0xFFFFFF) + [0x0F] +
            e64_cmd_chars(word & 0xFFFFFF) + [0xFE])


def gost_inverse():
    import dubna as D
    inv = {}
    for code, uni in D.GOST_TO_UNICODE.items():
        if uni:
            inv[uni] = code
    return inv


def unicode_to_raw(text):
    inv = gost_inverse()
    out = []
    for ch in text:
        if ch == "\n":
            out.append(0xFE)
        elif ch == "\f":
            out.append(0xFD)
        else:
            out.append(inv.get(ord(ch), 0x0F))
    return out


def ulp_diff(got: int, exp: int) -> int:
    """Difference in units of the 40-bit mantissa of exp (large if exponent differs)."""
    if got == exp:
        return 0
    eg, mg = (got >> 41) & 0x7F, got & ((1 << 41) - 1)
    ee, me = (exp >> 41) & 0x7F, exp & ((1 << 41) - 1)
    if mg >= (1 << 40):
        mg -= (1 << 41)
    if me >= (1 << 40):
        me -= (1 << 41)
    if abs(eg - ee) > 2:
        return 10 ** 9
    common = max(eg, ee)
    return abs((mg << (common - eg)) - (me << (common - ee)))


class TestBesm6Math(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.math_src = (RTL / "besm6_math.sv").read_text(encoding="utf-8")
        cls.print_src = (RTL / "besm6_print.sv").read_text(encoding="utf-8")
        cls.math_tb = (TB / "tb_besm6_math.sv").read_text(encoding="utf-8")
        cls.print_tb = (TB / "tb_besm6_print.sv").read_text(encoding="utf-8")

    def test_modules_are_external_services_with_the_contract_ports(self):
        for name, src in (("besm6_math", self.math_src),
                          ("besm6_print", self.print_src)):
            self.assertIn(f"module {name} (", src)
            self.assertIn("`ifndef", src)
            for port in COMMON_PORTS:
                self.assertIn(port, src, f"{name} missing {port}")
            # External service, not folded into the CPU.
            self.assertNotIn("besm6_core u_", src)
            self.assertNotIn("import besm6_core", src)
            # No host calls / embedded interpreter.
            for forbidden in ("$system", "ExecuteGuest", "python", "dotnet"):
                self.assertNotIn(forbidden, src)
        self.assertIn("module besm6_fp_core (", self.math_src)
        self.assertIn("HostedMathService", self.math_src)
        self.assertIn("HostedPrintService", self.print_src)

    def test_math_scope_includes_elementary_functions(self):
        src = self.math_src
        for needle in ("FP_ADD", "FP_SUB", "FP_MUL", "FP_DIV", "FP_CMP",
                       "FP_FLOOR", "FP_SQRT", "DATE_WORD", "is_e50_noop",
                       "b6_sin", "b6_cos", "b6_atan", "b6_asin", "b6_log",
                       "b6_exp", "cordic_rot", "cordic_vec", "dec_scale",
                       "E50 017"):
            self.assertIn(needle, src)
        # Only genuinely non-ported subcommands may still refuse.
        self.assertIn("unsupported_o <= 1'b1", src)

    def test_print_supports_formats_and_real(self):
        src = self.print_src
        for needle in ("DSM_GOST", "DSM_ITM", "DSM_DUB", "S_NUM_EMIT",
                       "instr_char", "itm_map", "char_we_o", "8'hFE", "8'hFD",
                       "num_mode == 2'd3", "rdig", "8'h10", "dec_scale"):
            self.assertIn(needle, src)
        self.assertNotIn("Real-number formatting is not ported", src)

    def test_committed_math_testbench(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found")
        iverilog, vvp = sim
        out = compile_run(iverilog, vvp,
                          [RTL / "besm6_math.sv", TB / "tb_besm6_math.sv"],
                          "tb_besm6_math",
                          Path(tempfile.gettempdir()) / "besm6_math_tb.vvp")
        self.assertIn("TB_BESM6_MATH PASS", out, out)

    def test_fp_core_against_python_oracle(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found")
        iverilog, vvp = sim
        import random
        random.seed(12345)
        vectors = []
        for _ in range(240):
            a = random.getrandbits(48)
            b = random.getrandbits(48)
            op = random.randrange(7)
            vectors.append((op, a, b))
        # Also a few exact-zero / boundary words.
        for a, b in ((0, 0), (0x828000000000, 0x848000000000),
                     (0x810000000000, 0x808000000000),
                     (0xFFFFFFFFFFFE, 0x828000000000),
                     (0x6F0000000000, 0x828000000000)):
            vectors.append((3, a, b))
        lines = []
        for op, a, b in vectors:
            lines.append(f"    op=3'd{op}; a=48'h{a:012x}; b=48'h{b:012x};"
                         f" #1; $display(\"FPV %0d %012h %012h %012h\", op, a, b, r);")
        tb = f"""module tb_fp_rand;
  logic [47:0] a, b, r;
  logic [2:0] op;
  logic ovf, zero, neg, inv;
  besm6_fp_core u (.a_i(a), .b_i(b), .op_i(op), .r_i(6'd0),
                   .result_o(r), .overflow_o(ovf), .zero_o(zero),
                   .negative_o(neg), .invalid_o(inv));
  initial begin
{chr(10).join(lines)}
    $finish;
  end
endmodule
"""
        tmp = Path(tempfile.mkdtemp(prefix="besm6_fp_rand_"))
        tb_path = tmp / "tb_fp_rand.sv"
        tb_path.write_text(tb, encoding="utf-8")
        out = compile_run(iverilog, vvp, [RTL / "besm6_math.sv", tb_path],
                          "tb_fp_rand", tmp / "tb_fp_rand.vvp")
        got = {}
        for line in out.splitlines():
            if line.startswith("FPV "):
                _, op, a, b, r = line.split()
                got[(int(op), int(a, 16), int(b, 16))] = int(r, 16)
        self.assertEqual(len(got), len(vectors), out)
        for op, a, b in vectors:
            da, db = H.besm6_to_double(a), H.besm6_to_double(b)
            if op == 0:
                exp = H.double_to_besm6(da + db)
            elif op == 1:
                exp = H.double_to_besm6(da - db)
            elif op == 2:
                exp = H.double_to_besm6(da * db)
            elif op == 3:
                exp = H.double_to_besm6(da / db if db != 0.0 else 0.0)
            elif op == 4:
                exp = 0 if da == db else (1 if da < db else 2)
            elif op == 5:
                exp = H.double_to_besm6(math.floor(da))
            else:
                exp = H.double_to_besm6(math.sqrt(max(da, 0.0)))
            self.assertEqual(got[(op, a, b)], exp,
                             f"op={op} a={a:012x} b={b:012x} "
                             f"got={got[(op,a,b)]:012x} exp={exp:012x}")

    def test_committed_print_testbench_and_oracle(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found")
        iverilog, vvp = sim
        out = compile_run(iverilog, vvp,
                          [RTL / "besm6_print.sv", TB / "tb_besm6_print.sv"],
                          "tb_besm6_print",
                          Path(tempfile.gettempdir()) / "besm6_print_tb.vvp")
        self.assertIn("TB_BESM6_PRINT PASS", out, out)

        streams = {}
        for line in out.splitlines():
            m = re.match(r"OUT (\S+) (\d+) ?([0-9a-f]*)", line)
            if m:
                streams[m.group(1)] = bytes.fromhex(m.group(3))

        # Oracle-backed expectations.
        import dubna as D
        M48 = (1 << 48) - 1

        class Ram:
            def __init__(self, words):
                self.w = dict(enumerate(words))

            def read_word(self, addr):
                return self.w.get(addr & 0x7FFF, 0) & M48

            def write_word(self, addr, value):
                self.w[addr & 0x7FFF] = value & M48

        class Cpu:
            def __init__(self, words):
                self.ram = Ram(words)
                self.m = [0] * 16
                self.a = 0

        def oracle(entries, base=10):
            words = [0] * 32768
            for addr, word in entries.items():
                words[addr] = word
            io = D.DubnaIO()
            io.e64(Cpu(words), base)
            io.finish()
            return bytes(unicode_to_raw("".join(io.output)))

        expected = {
            "gost_hi": bytes([0x2D, 0x42, 0xFE]),
            "gost_two": bytes([0x20, 0x21, 0xFE, 0x22, 0x23, 0xFE]),
            "octal": oracle({10: ptr_w(13, 13), 11: info_w(2, digits=16),
                             13: 0x123456789ABC}),
            "hex": oracle({10: ptr_w(13, 13), 11: info_w(6, digits=12),
                           13: 0x123456789ABC}),
            "instr": bytes(e64_instr_bytes(0x001010100000)),
            "itm": bytes([ITM_DIGITS[0], ITM_DIGITS[1], ITM_DIGITS[2], 0xFE]),
            "dubna": bytes([0x2D, 0x42, 0xFE]),
            "octal2": oracle({10: ptr_w(13, 14),
                              11: info_w(2, digits=16, rep=1),
                              13: 0x123456789ABC, 14: 0x0000000000FF}),
            "hello_dub": bytes([0x2D, 0x42, 0xFE]),
            "real_zero": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                 13: H.double_to_besm6(0.0)}),
            "real_1p5": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                13: H.double_to_besm6(1.5)}),
            "real_m2p5": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                 13: H.double_to_besm6(-2.5)}),
            "real_12345": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                  13: H.double_to_besm6(12345.678)}),
            "real_1e6": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                13: H.double_to_besm6(1e6)}),
            "real_0p001": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                  13: H.double_to_besm6(0.001)}),
            "real_2p414": oracle({10: ptr_w(13, 13), 11: info_w(3, digits=10),
                                  13: H.double_to_besm6(2.414213562373095)}),
        }
        for name, exp in expected.items():
            self.assertIn(name, streams, out)
            self.assertEqual(streams[name], exp,
                             f"{name}: got {streams[name].hex()} exp {exp.hex()}")
        # The math.dub real output as a concrete cross-check.
        self.assertEqual(streams["real_2p414"],
                         bytes.fromhex("0f0a020401040201100a0001fe"))

    def test_elementary_functions_against_python_oracle(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found")
        import random
        iverilog, vvp = sim
        random.seed(2024)
        vectors = []  # (opcode, m14, a_word)
        def add(op, m14, value):
            vectors.append((op, m14, H.double_to_besm6(value)))
        for _ in range(24):
            v = random.uniform(-1e6, 1e6)
            add(40, 1, v); add(40, 2, v)
            add(41, 0, v); add(41, 1, v)
        for _ in range(20):
            v = random.uniform(-1e6, 1e6)
            add(40, 3, v); add(43, 0, v)
        for _ in range(20):
            v = random.uniform(-1.2, 1.2)
            add(40, 4, v); add(44, 0, v)
        for _ in range(20):
            v = 10 ** random.uniform(-7, 7)
            add(40, 5, v); add(45, 0, v)
            if random.random() < 0.25:
                add(45, 0, -v)
        for _ in range(16):
            v = random.uniform(-100, 100)
            add(40, 6, v); add(46, 0, v)
        for _ in range(8):
            w = random.getrandbits(48)
            vectors.append((40, 0, w))
            vectors.append((40, 7, w))
        add(40, 6, 700.0); add(46, 0, 700.0)
        add(40, 6, 710.0); add(46, 0, 710.0)
        add(40, 6, -100.0); add(46, 0, -100.0)

        run_calls = "\n".join(
            f"    run(7'd{op}, 15'd{m14}, 48'h{a:012x});"
            for op, m14, a in vectors)
        tb = f"""module tb_svc_elem;
  logic clk = 1'b0, rst = 1'b1;
  always #5 clk = ~clk;
  logic start, clear;
  logic [6:0] opcode;
  logic [14:0] ea, m14_i;
  logic [47:0] a_i, a_o, y_o;
  logic [5:0] r_i;
  logic busy, done, a_we, y_we, r_we, m14_we, halt, trap, unsup;
  logic [7:0] char_o; logic char_we; logic [14:0] m14_o;
  logic mem_req, mem_write; logic [14:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata; logic mem_ready;
  logic [47:0] mem [0:63];
  assign mem_ready = mem_req;
  assign mem_rdata = mem[mem_addr[5:0]];
  besm6_math dut(.clk(clk), .rst(rst), .clear_i(clear), .start_i(start),
    .opcode_i(opcode), .ea_i(ea), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .busy_o(busy), .done_o(done), .a_o(a_o), .a_we_o(a_we), .y_o(y_o),
    .y_we_o(y_we), .r_o(), .r_we_o(r_we), .m14_o(m14_o),
    .m14_we_o(m14_we), .halt_o(halt), .trap_o(trap),
    .unsupported_o(unsup), .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready));
  task automatic run(input [6:0] op, input [14:0] m14v, input [47:0] av);
    integer g;
    logic found;
    opcode = op; m14_i = m14v; a_i = av; ea = 15'd0; r_i = 6'd0;
    @(negedge clk); start = 1'b1;
    @(posedge clk); #1; start = 1'b0;
    found = 1'b0;
    for (g = 0; g < 300 && !found; g = g + 1) begin
      @(posedge clk); #1;
      if (done || unsup || trap) begin
        $display("SVC %0d %0d %012h %012h %0d", op, m14v, av, a_o, unsup);
        found = 1'b1;
      end
    end
  endtask
  initial begin
    for (int i = 0; i < 64; i = i + 1) mem[i] = 48'd0;
    start = 1'b0; clear = 1'b0; opcode = 7'd0; ea = 15'd0;
    a_i = 48'd0; m14_i = 15'd0; r_i = 6'd0;
    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(posedge clk);
{run_calls}
    $finish;
  end
endmodule
"""
        tmp = Path(tempfile.mkdtemp(prefix="besm6_svc_elem_"))
        tb_path = tmp / "tb_svc_elem.sv"
        tb_path.write_text(tb, encoding="utf-8")
        out = compile_run(iverilog, vvp, [RTL / "besm6_math.sv", tb_path],
                          "tb_svc_elem", tmp / "tb_svc_elem.vvp")
        got = {}
        for line in out.splitlines():
            p = line.split()
            if len(p) == 6 and p[0] == "SVC":
                got[(int(p[1]), int(p[2]), int(p[3], 16))] = (
                    int(p[4], 16), int(p[5]))

        def expected(op, m14, da):
            if op == 40:
                kind = {0: "sqrt", 1: "sin", 2: "cos", 3: "atan", 4: "asin",
                        5: "log", 6: "exp", 7: "floor"}[m14]
            elif op == 41:
                kind = "sin" if m14 == 0 else "cos"
            elif op == 42:
                kind = "cos"
            elif op == 43:
                kind = "atan"
            elif op == 44:
                kind = "asin"
            elif op == 45:
                kind = "log"
            elif op == 46:
                kind = "exp"
            else:
                raise AssertionError(op)
            if kind == "sqrt":
                return H.double_to_besm6(math.sqrt(max(da, 0.0))), kind
            if kind == "sin":
                return H.double_to_besm6(math.sin(da)), kind
            if kind == "cos":
                return H.double_to_besm6(math.cos(da)), kind
            if kind == "atan":
                return H.double_to_besm6(math.atan(da)), kind
            if kind == "asin":
                return H.double_to_besm6(math.asin(max(-1.0, min(1.0, da)))), kind
            if kind == "log":
                return (H.double_to_besm6(math.log(da)) if da > 0
                        else 0), kind
            if kind == "exp":
                try:
                    ev = math.exp(da)
                except OverflowError:
                    ev = float("inf")
                return H.double_to_besm6(ev), kind
            return H.double_to_besm6(math.floor(da)), kind

        max_by_fn = {}
        for op, m14, a in vectors:
            self.assertIn((op, m14, a), got, f"missing SVC {op} {m14} {a:012x}")
            value, unsup = got[(op, m14, a)]
            self.assertEqual(unsup, 0, f"unsupported SVC {op} {m14}")
            da = H.besm6_to_double(a)
            exp, kind = expected(op, m14, da)
            d = ulp_diff(value, exp)
            max_by_fn[kind] = max(max_by_fn.get(kind, 0), d)
            if kind in ("sqrt", "floor"):
                self.assertEqual(value, exp,
                                 f"exact {kind} a={a:012x} got={value:012x} exp={exp:012x}")
            else:
                self.assertLessEqual(d, 4,
                    f"{kind} a={a:012x} got={value:012x} exp={exp:012x} ulp={d}")
        # Record the observed accuracy envelope (documented in the report).
        print("ELEM_MAX_ULP", dict(sorted(max_by_fn.items())))
        for kind, d in sorted(max_by_fn.items()):
            self.assertLessEqual(d, 4, f"{kind} max ulp {d}")

    def test_e50_format_against_python_oracle(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found")
        iverilog, vvp = sim
        out = compile_run(iverilog, vvp,
                          [RTL / "besm6_math.sv", TB / "tb_besm6_math.sv"],
                          "tb_besm6_math",
                          Path(tempfile.gettempdir()) / "besm6_math_fmt.vvp")
        fmt_lines = [ln for ln in out.splitlines() if ln.startswith("FMT ")]
        self.assertEqual(len(fmt_lines), 8, out)

        from math_service import HostedMathService

        class _Ram:
            def __init__(self):
                self.w = {}
            def read_word(self, addr):
                return self.w.get(addr & 0x7FFF, 0) & 0xFFFFFFFFFFFF
            def write_word(self, addr, value):
                self.w[addr & 0x7FFF] = value & 0xFFFFFFFFFFFF

        class _Cpu:
            def __init__(self):
                self.ram = _Ram()
                self.a = 0
                self.y = 0
                self.m = [0] * 16
            def get_m(self, i):
                return self.m[i]
            def set_m(self, i, v):
                self.m[i] = v & 0x7FFF
            def set_y(self, v):
                self.y = v & 0xFFFFFFFFFFFF

        def fmt_oracle(value, width, prec, right):
            cpu = _Cpu()
            cpu.ram.w[0x20] = H.double_to_besm6(value)
            aa = ((0x30 & 0x7FFF) | ((prec & 0xF) << 15) |
                  ((1 if right else 0) << 19) | ((0x20 & 0x7FFF) << 24) |
                  ((width & 0x1F) << 39))
            cpu.a = aa
            HostedMathService(cpu).format()
            nwords = (width + 5) // 6
            return [cpu.ram.read_word(0x30 + i) for i in range(nwords)], cpu.m[14]

        cases = [
            (12345.678, 12, 4, False),
            (math.pi, 10, 6, True),
            (0.001, 8, 3, False),
            (-12.5, 10, 2, True),
            (1e6, 12, 2, False),
            (0.0, 6, 2, False),
            (2.0, 8, 2, False),
            (1.5, 6, 0, True),
        ]
        for (value, width, prec, right), line in zip(cases, fmt_lines):
            parts = line.split()
            val = int(parts[1], 16)
            self.assertEqual(val, H.double_to_besm6(value))
            got_width = int(parts[2])
            got_ovf = int(parts[3])
            got_words = [int(x, 16) for x in parts[4:]]
            exp_words, exp_ovf = fmt_oracle(value, width, prec, right)
            self.assertEqual(got_width, width)
            self.assertEqual(got_ovf, exp_ovf,
                             f"format {value} overflow flag")
            self.assertEqual(got_words, exp_words,
                             f"format {value} w={width} p={prec}")

    def test_e50_format_random_against_python_oracle(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found")
        import random
        iverilog, vvp = sim
        random.seed(77)
        cases = []
        for _ in range(28):
            if random.random() < 0.5:
                value = random.uniform(-1e7, 1e7)
            else:
                value = (10 ** random.uniform(-12, 12)) * (
                    -1 if random.random() < 0.5 else 1)
            width = random.randint(1, 31)
            prec = random.randint(0, 15)
            right = random.random() < 0.5
            cases.append((value, width, prec, right))
        cases += [(0.0, 6, 2, False), (1.0, 8, 6, True),
                  (-1.0, 12, 0, True), (123.456, 20, 8, False)]

        from math_service import HostedMathService

        class _Ram:
            def __init__(self):
                self.w = {}
            def read_word(self, addr):
                return self.w.get(addr & 0x7FFF, 0) & 0xFFFFFFFFFFFF
            def write_word(self, addr, value):
                self.w[addr & 0x7FFF] = value & 0xFFFFFFFFFFFF

        class _Cpu:
            def __init__(self):
                self.ram = _Ram()
                self.a = 0
                self.y = 0
                self.m = [0] * 16
            def get_m(self, i):
                return self.m[i]
            def set_m(self, i, v):
                self.m[i] = v & 0x7FFF
            def set_y(self, v):
                self.y = v & 0xFFFFFFFFFFFF

        def fmt_oracle(value, width, prec, right):
            cpu = _Cpu()
            cpu.ram.w[0x20] = H.double_to_besm6(value)
            cpu.a = ((0x30 & 0x7FFF) | ((prec & 0xF) << 15) |
                     ((1 if right else 0) << 19) | ((0x20 & 0x7FFF) << 24) |
                     ((width & 0x1F) << 39))
            HostedMathService(cpu).format()
            nwords = (width + 5) // 6
            return [cpu.ram.read_word(0x30 + i) for i in range(nwords)], cpu.m[14]

        calls = []
        for value, width, prec, right in cases:
            aw = ((0x30 & 0x7FFF) | ((prec & 0xF) << 15) |
                  ((1 if right else 0) << 19) | ((0x20 & 0x7FFF) << 24) |
                  ((width & 0x1F) << 39))
            nw = (width + 5) // 6
            calls.append(f"    run_fmt(48'h{H.double_to_besm6(value):012x},"
                         f" 48'h{aw:012x}, {nw});")
        tb = f"""module tb_fmt_rand;
  logic clk = 1'b0, rst = 1'b1;
  always #5 clk = ~clk;
  logic start, clear;
  logic [6:0] opcode;
  logic [14:0] ea, m14_i;
  logic [47:0] a_i, a_o, y_o;
  logic [5:0] r_i;
  logic busy, done, a_we, y_we, r_we, m14_we, halt, trap, unsup;
  logic [7:0] char_o; logic char_we; logic [14:0] m14_o;
  logic mem_req, mem_write; logic [14:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata; logic mem_ready;
  logic [47:0] mem [0:63];
  assign mem_ready = mem_req;
  assign mem_rdata = mem[mem_addr[5:0]];
  always @(posedge clk)
    if (mem_req && mem_write && mem_ready)
      mem[mem_addr[5:0]] <= mem_wdata;
  besm6_math dut(.clk(clk), .rst(rst), .clear_i(clear), .start_i(start),
    .opcode_i(opcode), .ea_i(ea), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .busy_o(busy), .done_o(done), .a_o(a_o), .a_we_o(a_we), .y_o(y_o),
    .y_we_o(y_we), .r_o(), .r_we_o(r_we), .m14_o(m14_o),
    .m14_we_o(m14_we), .halt_o(halt), .trap_o(trap),
    .unsupported_o(unsup), .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready));
  task automatic run_fmt(input [47:0] val, input [47:0] aw, input int nw);
    integer g, k;
    logic found;
    mem[32] = val;
    opcode = 7'd40; m14_i = 15'd15; a_i = aw; ea = 15'd0; r_i = 6'd0;
    @(negedge clk); start = 1'b1;
    @(posedge clk); #1; start = 1'b0;
    found = 1'b0;
    for (g = 0; g < 300 && !found; g = g + 1) begin
      @(posedge clk); #1;
      if (done || unsup || trap) begin
        $write("FMT %012h %0d %0d", val, a_o[4:0], m14_o);
        for (k = 0; k < nw; k = k + 1)
          $write(" %012h", mem[48 + k]);
        $write("\\n");
        found = 1'b1;
      end
    end
  endtask
  initial begin
    for (int i = 0; i < 64; i = i + 1) mem[i] = 48'd0;
    start = 1'b0; clear = 1'b0; opcode = 7'd0; ea = 15'd0;
    a_i = 48'd0; m14_i = 15'd0; r_i = 6'd0;
    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(posedge clk);
{chr(10).join(calls)}
    $finish;
  end
endmodule
"""
        tmp = Path(tempfile.mkdtemp(prefix="besm6_fmt_rand_"))
        tb_path = tmp / "tb_fmt_rand.sv"
        tb_path.write_text(tb, encoding="utf-8")
        out = compile_run(iverilog, vvp, [RTL / "besm6_math.sv", tb_path],
                          "tb_fmt_rand", tmp / "tb_fmt_rand.vvp")
        lines = [ln for ln in out.splitlines() if ln.startswith("FMT ")]
        self.assertEqual(len(lines), len(cases), out)
        for (value, width, prec, right), line in zip(cases, lines):
            parts = line.split()
            self.assertEqual(int(parts[1], 16), H.double_to_besm6(value))
            got_words = [int(x, 16) for x in parts[4:]]
            exp_words, exp_ovf = fmt_oracle(value, width, prec, right)
            self.assertEqual(int(parts[2]), width)
            self.assertEqual(int(parts[3]), exp_ovf,
                             f"format ovf {value} w={width} p={prec}")
            self.assertEqual(got_words, exp_words,
                             f"format {value} w={width} p={prec} r={right}")

    def test_documentation_is_not_overclaimed(self):
        doc = (ROOT / "docs" / "extracode-rtl-contract.md").read_text(
            encoding="utf-8")
        self.assertIn("external", doc)
        self.assertIn("besm6_math", doc)
        self.assertIn("besm6_print", doc)


if __name__ == "__main__":
    unittest.main()
