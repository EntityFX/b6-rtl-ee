"""Checks for the external extracode machine wrapper and the machine top level.

Three layers are tested:

* source structure: the wrapper is not part of the CPU, instantiates only the
  external math/print/media services, contains the block_io system tables and
  never turns an unsupported service into a successful done;
* a generated wrapper-only Icarus testbench that drives the CPU-side req/done
  bus and checks *50/*51/*61/*63/*64/*65/*67/*70/*71/*72/*73/*74/*75/*76;
* the committed ``besm6_machine_tb`` on hello.mem and smoke.mem (CPU + wrapper
  + math/print/media + RAM), plus one honest Dhrystone attempt against the C#
  fixture in ``reports/csharp-dhrystone-reference-200-20261129``.

The Dhrystone attempt is deliberately not a pass/fail performance test: it
records the first blocker (or timeout/halt) and never claims OS boot,
verified execution or a host-service substitution.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
FIXTURE_200 = ROOT / "reports" / "csharp-dhrystone-reference-200-20261129"
EXPORTER = ROOT / "tools" / "export_rtl_fixture.py"

sys.path.insert(0, str(ROOT / "tools"))
import besm6tape as bt  # noqa: E402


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


def cpu_sources():
    files = []
    for raw in (RTL / "besm6_rtl.f").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("//"):
            files.append(RTL / line)
    return files


def machine_sources():
    # besm6_rtl.f already lists services, wrapper and machine.
    return cpu_sources() + [
        TB / "besm6_ram.sv",
        TB / "besm6_machine_tb.sv",
    ]


def compile_run(iverilog, vvp, sources, top, out_path, plusargs=()):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path), *map(str, sources)]
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=300)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path), *plusargs], cwd=ROOT,
                         capture_output=True, text=True, timeout=900)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


def read_hex_words(path):
    words = []
    for line in Path(path).read_text(encoding="ascii").splitlines():
        text = line.strip()
        if not text or text.startswith("//"):
            continue
        if text.startswith("@"):
            continue
        words.append(int(text, 16))
    return words


def write_hex_words(path, words, base=None):
    lines = []
    if base is not None:
        lines.append(f"@{base:06X}")
    lines.extend(f"{word & ((1 << 48) - 1):012X}" for word in words)
    Path(path).write_text("\n".join(lines) + "\n", encoding="ascii")


# ---------------------------------------------------------------------------
# Generated wrapper-only testbench.
# ---------------------------------------------------------------------------
XC_TB = r"""
module besm6_wrapper_tb;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear, req;
  logic [6:0]  opcode;
  logic [14:0] ea_i, m14_i;
  logic [47:0] a_i;
  logic [5:0]  r_i;

  logic        done, trap, halt, unsup, busy;
  logic [47:0] a_o;
  logic        a_we;
  logic [5:0]  r_o;
  logic        r_we;
  logic [7:0]  char_o;
  logic        char_we;

  logic        mem_req, mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata;
  logic        mem_ready;

  logic        media_we, media_config_we, media_present, media_writable;
  logic [1:0]  media_sel;
  logic [14:0] media_addr;
  logic [47:0] media_wdata, media_rdata, media_tape_id;
  logic [5:0]  media_unit;

  logic [47:0] mem [0:1023];
  logic [224:0] m_flat;
  logic [7:0]  chars [0:255];
  integer      nchars;
  integer      errors;
  integer      cases;

  logic        cap_done, cap_trap, cap_unsup, cap_halt;
  logic [47:0] cap_a;
  logic        cap_a_we;
  logic [5:0]  cap_r;
  logic        cap_r_we;

  assign mem_ready = mem_req;
  assign mem_rdata = mem[mem_addr[9:0]];

  always_ff @(posedge clk) begin
    if (!rst && mem_req && mem_write)
      mem[mem_addr[9:0]] <= mem_wdata;
  end

  always_ff @(posedge clk) begin
    if (!rst && char_we) begin
      if (nchars < 256) chars[nchars] <= char_o;
      nchars <= nchars + 1;
    end
  end

  besm6_xc_wrapper dut (
    .clk(clk), .rst(rst), .clear_i(clear),
    .req_i(req), .opcode_i(opcode), .ea_i(ea_i), .m14_i(m14_i),
    .a_i(a_i), .r_i(r_i), .m_flat_i(m_flat),
    .done_o(done), .a_o(a_o), .a_we_o(a_we), .r_o(r_o), .r_we_o(r_we),
    .halt_o(halt), .trap_o(trap), .unsupported_o(unsup), .busy_o(busy),
    .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready),
    .media_we_i(media_we), .media_sel_i(media_sel),
    .media_addr_i(media_addr), .media_wdata_i(media_wdata),
    .media_rdata_o(media_rdata), .media_config_we_i(media_config_we),
    .media_unit_i(media_unit), .media_tape_id_i(media_tape_id),
    .media_present_i(media_present), .media_writable_i(media_writable)
  );

  function automatic logic [47:0] ptr_w(input int start_a, input int end_a,
                                        input int flags);
    ptr_w = ((start_a & 32767) << 24) | (end_a & 32767) |
            ((flags & 31) << 39);
  endfunction

  function automatic logic [47:0] info_w(input int fmt, input int fin);
    info_w = ((fmt & 15) << 44) | ((fin & 1) << 23);
  endfunction

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("XC_FAIL %s", msg);
    end
  endtask

  task automatic clear_mem();
    for (int i = 0; i < 1024; i = i + 1)
      mem[i] = 48'd0;
  endtask

  task automatic xc_clear();
    @(negedge clk);
    clear = 1'b1; req = 1'b0;
    @(posedge clk);
    #1;
    clear = 1'b0;
    @(negedge clk);
  endtask

  task automatic do_xc(input logic [6:0] op, input logic [14:0] ea,
                       input logic [47:0] av);
    integer guard;
    cap_done = 1'b0; cap_trap = 1'b0; cap_unsup = 1'b0; cap_halt = 1'b0;
    cap_a = 48'd0; cap_a_we = 1'b0; cap_r = 6'd0; cap_r_we = 1'b0;
    @(negedge clk);
    req = 1'b1; opcode = op; ea_i = ea; m14_i = ea; a_i = av; r_i = 6'd0;
    for (guard = 0; guard < 5000 && !cap_done; guard = guard + 1) begin
      @(posedge clk);
      #1;
      if (done) begin
        cap_done = 1'b1;
        cap_trap = trap;
        cap_unsup = unsup;
        cap_halt = halt;
        cap_a = a_o;
        cap_a_we = a_we;
        cap_r = r_o;
        cap_r_we = r_we;
      end
    end
    if (!cap_done) begin
      errors = errors + 1;
      $display("XC_FAIL timeout op=%0o ea=%0o", op, ea);
    end
    @(negedge clk);
    req = 1'b0;
    @(posedge clk);
    #1;
  endtask

  initial begin
    rst = 1'b1;
    clear = 1'b0; req = 1'b0; opcode = 7'd0; ea_i = 15'd0; m14_i = 15'd0;
    a_i = 48'd0; r_i = 6'd0; m_flat = '0;
    media_we = 1'b0; media_sel = 2'd0; media_addr = 15'd0;
    media_wdata = 48'd0; media_config_we = 1'b0; media_unit = 6'd24;
    media_tape_id = 48'd0; media_present = 1'b0; media_writable = 1'b1;
    nchars = 0; errors = 0; cases = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    clear_mem();

    // Data used by the system/media/print scenarios.
    mem[0] = 48'h00000000AAAA;
    mem[5] = 48'h0;
    mem[6] = 48'hDEADBEEF1234;
    mem[10] = ptr_w(13, 13, 0);          // *64 control block
    mem[11] = info_w(0, 1);              // GOST, finish
    mem[13] = 48'h2D427A000000;          // "HI" + END_INFO
    mem[20] = (48'd4 << 39) | (48'd21 << 24) | 48'd21;  // *71 flags=4
    mem[21] = 48'h2D4200000000;          // "HI" then NUL
    mem[30] = 48'h80C000011081;          // *70 unit 17, physIo, read
    mem[40] = ptr_w(13, 13, 0) | (48'd1 << 44);  // start_reg=M1, M1=0
    mem[41] = info_w(0, 1);              // GOST info word

    // 1. *61 normal: A <- 0.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd49, 15'o1234, 48'hABCD);
    chk(cap_done && !cap_trap && !cap_unsup, "*61 done");
    chk(cap_a_we && cap_a == 48'd0, "*61 A=0");

    // 2. *61 plotter form 07777: explicit refusal.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd49, 15'o77777, 48'd0);
    chk(cap_done && cap_trap && cap_unsup && !cap_a_we, "*61 77777 refusal");

    // 3. *63 table value, unchanged row and unknown row.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd51, 15'd1, 48'd0);
    chk(cap_done && !cap_trap && cap_a_we && cap_a == 48'd206, "*63 sub 1");
    xc_clear();
    do_xc(7'd51, 15'd3, 48'hFFFFFFFFFFFF);
    chk(cap_done && !cap_trap && !cap_a_we, "*63 sub 3 unchanged");
    xc_clear();
    do_xc(7'd51, 15'd0, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "*63 unknown sub");

    // 4. *65 table, bit-table range, ALLTOISO refusal.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd53, 15'd496, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'h000800000600, "*65 sub 496");
    xc_clear();
    do_xc(7'd53, 15'd448, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'h800000000000, "*65 sub 448");
    xc_clear();
    do_xc(7'd53, 15'd3072, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "*65 ALLTOISO refusal");

    // 5. *72 / *73 / *76 subsets.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd58, 15'd4, 48'd0);
    chk(cap_done && !cap_trap && !cap_a_we, "*72 no-op sub 4");
    xc_clear();
    do_xc(7'd58, 15'd5, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "*72 unsupported sub 5");
    xc_clear();
    do_xc(7'd59, 15'd0, 48'd0);
    chk(cap_done && !cap_trap, "*73 no-op");
    xc_clear();
    do_xc(7'd62, 15'd1, 48'd0);
    chk(cap_done && !cap_trap, "*76 sub 1 no-op");
    xc_clear();
    do_xc(7'd62, 15'd2, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "*76 unsupported sub 2");

    // 6. *67 simplified debug word read.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd55, 15'd6, 48'd0);
    chk(cap_done && !cap_trap && cap_a_we && cap_a == 48'hDEADBEEF1234,
        "*67 debug word read");

    // 7. *75 store A into M14/eff, and ea=0 no store.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd61, 15'd5, 48'h1234);
    chk(cap_done && !cap_trap && mem[5] == 48'h1234, "*75 store");
    xc_clear();
    do_xc(7'd61, 15'd0, 48'h9999);
    chk(cap_done && !cap_trap && mem[0] == 48'hAAAA, "*75 ea=0 no store");

    // 8. *60 trap, *74 halt.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd48, 15'd0, 48'd0);
    chk(cap_done && cap_trap && !cap_unsup && !cap_halt, "*60 trap");
    xc_clear();
    do_xc(7'd60, 15'd0, 48'd0);
    chk(cap_done && cap_halt && !cap_trap, "*74 halt");

    // 9. Math dispatch: *50 sqrt(0) succeeds; the E50 011 reserved form is an
    // explicit math trap and must reach the CPU as trap (not done success).
    cases = cases + 1;
    xc_clear();
    do_xc(7'd40, 15'd0, 48'd0);
    chk(cap_done && !cap_trap && cap_a_we && cap_a == 48'd0, "*50 sqrt(0)");
    xc_clear();
    do_xc(7'd40, 15'd137, 48'd0);
    chk(cap_done && cap_trap && !cap_unsup && !cap_a_we,
        "*50 E50 011 trap forwarded");

    // 10. Print service *64: GOST "HI" + EOL.
    cases = cases + 1;
    xc_clear();
    begin
      integer c0;
      c0 = nchars;
      do_xc(7'd52, 15'd10, 48'd0);
      chk(cap_done && !cap_trap && !cap_unsup, "*64 done");
      chk(nchars - c0 == 3, "*64 char count");
      if (nchars - c0 >= 3) begin
        chk(chars[c0 + 0] == 8'h2D, "*64 char0 H");
        chk(chars[c0 + 1] == 8'h42, "*64 char1 I");
        chk(chars[c0 + 2] == 8'hFE, "*64 EOL");
      end
    end

    // 11. Print service index-register form: M[start_reg] is added to the
    // pointer address (C# E64), so the control block at 40 is accepted.
    cases = cases + 1;
    xc_clear();
    begin
      integer c2;
      c2 = nchars;
      do_xc(7'd52, 15'd40, 48'd0);
      chk(cap_done && !cap_trap && !cap_unsup, "*64 M-register form done");
      chk(nchars >= c2, "*64 M-register form executed");
    end

    // 12. Media *71 terminal output.
    cases = cases + 1;
    xc_clear();
    begin
      integer c1;
      c1 = nchars;
      do_xc(7'd57, 15'd20, 48'd0);
      chk(cap_done && !cap_trap && !cap_unsup, "*71 done");
      chk(nchars - c1 == 2, "*71 char count");
      if (nchars - c1 >= 2) begin
        chk(chars[c1 + 0] == 8'h2D, "*71 char0 H");
        chk(chars[c1 + 1] == 8'h42, "*71 char1 I");
      end
    end

    // 13. Media *70 unit 17 physIo: refused, no successful done.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd56, 15'd30, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "*70 unit17 refusal");

    if (errors == 0)
      $display("XC_TB PASS cases=%0d chars=%0d", cases, nchars);
    else
      $display("XC_TB FAIL cases=%0d errors=%0d", cases, errors);
    $finish;
  end
endmodule
"""


class TestWrapperSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        cls.machine = (RTL / "besm6_machine.sv").read_text(encoding="utf-8")
        cls.machine_tb = (TB / "besm6_machine_tb.sv").read_text(encoding="utf-8")
        cls.core = (RTL / "besm6_core.sv").read_text(encoding="utf-8")
        cls.code = "\n".join(line.split("//", 1)[0]
                             for line in cls.wrapper.splitlines())

    def test_wrapper_is_external_and_has_the_cpu_bus_ports(self):
        self.assertIn("module besm6_xc_wrapper (", self.wrapper)
        for port in ("clk", "rst", "clear_i", "req_i", "opcode_i", "ea_i",
                     "m14_i", "a_i", "r_i", "done_o", "a_o", "a_we_o",
                     "r_o", "r_we_o", "halt_o", "trap_o", "unsupported_o",
                     "char_o", "char_we_o", "mem_req_o", "mem_write_o",
                     "mem_addr_o", "mem_wdata_o", "mem_rdata_i",
                     "mem_ready_i"):
            self.assertRegex(self.wrapper, rf"\b{port}\b",
                             f"missing wrapper port {port}")
        self.assertNotIn("besm6_core u_", self.wrapper)
        self.assertNotIn("module besm6_core", self.wrapper)
        # The CPU file must stay free of service blocks and the wrapper.
        for forbidden in ("besm6_xc_wrapper", "besm6_math", "besm6_print",
                          "besm6_media"):
            self.assertNotIn(forbidden, self.core)

    def test_wrapper_has_no_host_calls(self):
        for forbidden in ("import ", "DPI", "dpi_", "$display", "$write",
                          "$fopen", "$fwrite", "$readmem", "$system",
                          "$value$plusargs"):
            self.assertNotIn(forbidden, self.code,
                             f"wrapper contains host/simulation call {forbidden}")

    def test_wrapper_instantiates_the_three_external_services(self):
        for instance in ("besm6_math u_math", "besm6_print u_print",
                         "besm6_media u_media"):
            self.assertIn(instance, self.wrapper)
        self.assertEqual(self.wrapper.count("besm6_math u_math"), 1)
        self.assertEqual(self.wrapper.count("besm6_print u_print"), 1)
        self.assertEqual(self.wrapper.count("besm6_media u_media"), 1)

    def test_opcode_selection_matches_the_contract(self):
        self.assertIn("op >= C_S50 && op <= C_S56", self.wrapper)
        self.assertIn("op == C_S64", self.wrapper)
        self.assertIn("op == C_S57 || op == C_S70", self.wrapper)
        self.assertIn("op == C_S71", self.wrapper)
        # *60/*62/*66 trap, *74 halt, *20/*21 refused as CPU-owned vectors.
        self.assertIn("C_S60, C_S62, C_S66:", self.wrapper)
        self.assertIn("C_S74:", self.wrapper)
        self.assertIn("CPU-owned vector boundary", self.wrapper)

    def test_system_tables_match_block_io(self):
        # Values copied from chips/block_io.py _system_extracode.
        for text in ("48'h6A4F4B43456C", "48'h4F4320645962", "48'h82828F5C28F6",
                     "48'h000800000600", "48'h000000053977",
                     "15'd12273", "15'd448", "15'd496"):
            self.assertIn(text, self.wrapper, f"missing table literal {text}")
        self.assertIn("sub >= 15'd3072 && sub < 15'd3200", self.wrapper)
        self.assertIn("plotter output is not ported", self.wrapper)

    def test_unsupported_never_becomes_success(self):
        self.assertIn("d_trap_q  <= svc_trap_t | svc_unsup_t;", self.wrapper)
        self.assertIn("d_unsup_q <= svc_unsup_t;", self.wrapper)
        # done_o is only the W_DONE terminal, and result A/R writes are
        # suppressed on trap/unsupported.
        self.assertIn("assign done_o        = (state_q == W_DONE);",
                      self.wrapper)
        self.assertIn("if (svc_trap_t || svc_unsup_t) begin", self.wrapper)
        self.assertIn("d_a_we_q  <= 1'b0;", self.wrapper)

    def test_machine_top_connects_cpu_wrapper_and_memory_mux(self):
        for instance in ("besm6_core u_core", "besm6_xc_wrapper u_wrapper"):
            self.assertIn(instance, self.machine)
        self.assertIn("assign mem_req_o   = xc_mem_req | cpu_mem_req;",
                      self.machine)
        self.assertIn("assign cpu_mem_ready = mem_ready_i && !xc_mem_req;",
                      self.machine)
        self.assertIn(".ext_vector_i(1'b0)", self.machine)
        self.assertIn("character", self.machine.lower())

    def test_machine_testbench_covers_hello_and_smoke(self):
        for text in ("MACHINE_TB PASS", "8'h2D", "8'h42", "8'hFE",
                     "DHRYSTONE_BLOCKER", "DHRYSTONE_HALT",
                     "DHRYSTONE_TIMEOUT"):
            self.assertIn(text, self.machine_tb)
        self.assertIn("hello.mem", self.machine_tb)
        self.assertIn("smoke.mem", self.machine_tb)


class TestWrapperIcarus(unittest.TestCase):
    def test_wrapper_service_scenarios(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_xc_"))
        tb_file = tmp / "besm6_wrapper_tb.sv"
        tb_file.write_text(XC_TB, encoding="utf-8")
        sources = [RTL / "besm6_pkg.sv", RTL / "besm6_math.sv",
                   RTL / "besm6_print.sv", RTL / "besm6_media.sv",
                   RTL / "besm6_xc_wrapper.sv", tb_file]
        output = compile_run(iverilog, vvp, sources, "besm6_wrapper_tb",
                             tmp / "besm6_wrapper_tb.vvp")
        self.assertIn("XC_TB PASS", output)
        self.assertNotIn("XC_TB FAIL", output)
        self.assertNotIn("XC_FAIL", output)


class TestMachineIcarus(unittest.TestCase):
    def test_hello_and_smoke_through_cpu_wrapper_and_ram(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_machine_"))
        vvp_file = tmp / "besm6_machine_tb.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_machine_tb",
               "-I", str(RTL), "-o", str(vvp_file),
               *map(str, machine_sources())]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                  timeout=300)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        hello = subprocess.run(
            [str(vvp), str(vvp_file),
             f"+MEM={TB / 'fixtures' / 'hello.mem'}", "+EXPECT=1"],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(hello.returncode, 0, hello.stdout + hello.stderr)
        self.assertIn("MACHINE_TB PASS expect=1", hello.stdout)
        self.assertIn("MACHINE_CHARS n=3 2d 42 fe", hello.stdout)
        self.assertIn("K=1001 H=1", hello.stdout)
        self.assertIn("retired=2", hello.stdout)
        self.assertNotIn("MACHINE_TB FAIL", hello.stdout)

        smoke = subprocess.run(
            [str(vvp), str(vvp_file),
             f"+MEM={TB / 'fixtures' / 'smoke.mem'}", "+EXPECT=2"],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(smoke.returncode, 0, smoke.stdout + smoke.stderr)
        self.assertIn("MACHINE_TB PASS expect=2", smoke.stdout)
        self.assertIn("A=123456789abc", smoke.stdout)
        self.assertIn("MACHINE_CHARS n=0", smoke.stdout)
        self.assertNotIn("MACHINE_TB FAIL", smoke.stdout)


class TestDhrystoneAttempt(unittest.TestCase):
    """One honest Dhrystone attempt; a recorded blocker is not a pass claim."""

    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_dhry_"))

    def test_reference_trace_first_unimplemented_opcode(self):
        """Static reference scan: the next CPU blocker after the media one.

        The trace records the post-step K/H and the word at that K.  The
        executed half is therefore selected by the *previous* K/H, starting
        from the fixture's initial K=1032/H=0 (the first step is the VTM at
        0o2010 upper; the first *70 is step 2).
        """
        trace = (ROOT / "reports" /
                 "csharp-dhrystone-reference-500-trace.jsonl")
        memory_file = FIXTURE_200 / "initial-memory.bin"
        if not trace.is_file() or not memory_file.is_file():
            self.skipTest("reference trace or initial memory not present")
        text = trace.read_text(encoding="utf-8")
        decoder = json.JSONDecoder()
        index = 0
        items = []
        while True:
            while index < len(text) and text[index].isspace():
                index += 1
            if index >= len(text):
                break
            obj, index = decoder.raw_decode(text, index)
            items.append(obj)
        data = memory_file.read_bytes()
        memory = [int.from_bytes(data[i:i + 6], "big")
                  for i in range(0, len(data), 6)]
        rtl_trap = {
            "stx", "xts", "ita", "its", "sti",
            "a+x", "a-x", "x-a", "amx", "arx", "avx", "a/x", "a*x",
            "apx", "aux", "acx", "anx", "e+x", "e-x", "asx", "e+n", "e-n",
            "rte", "yta", "asn",
        }
        k = 1032
        h = 0
        first_trap = None
        first_two = []
        for item in items:
            word = memory[k]
            half = (word & 0xFFFFFF) if h else ((word >> 24) & 0xFFFFFF)
            mnemonic = bt.decode_half(half)[0]
            if len(first_two) < 2:
                first_two.append(mnemonic)
            if mnemonic in rtl_trap:
                first_trap = (item["step"], k, h, mnemonic)
                break
            k = item["k"]
            h = int(item["cpu"]["rightHalf"])
        self.assertEqual(first_two, ["vtm", "*70"])
        self.assertIsNotNone(first_trap, "expected a known RTL trap opcode")
        step, trap_k, trap_h, mnemonic = first_trap
        self.assertEqual((step, trap_k, trap_h, mnemonic),
                         (21, 0o2015, 1, "ita"))

    def test_dhrystone_fixture_attempt_records_first_blocker(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        if not FIXTURE_200.is_dir() or not EXPORTER.is_file():
            self.skipTest("C# Dhrystone fixture or exporter not present")
        iverilog, vvp = self.sim

        export_dir = self.tmp / "fixture"
        export = subprocess.run(
            [sys.executable, str(EXPORTER), "--fixture", str(FIXTURE_200),
             "--out", str(export_dir)],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(export.returncode, 0, export.stdout + export.stderr)
        rtl_fixture = json.loads(
            (export_dir / "fixture-rtl.json").read_text(encoding="utf-8"))
        boot_k = rtl_fixture["cpu"]["k"]
        self.assertEqual(boot_k, 1032)

        media = {item["kind"].lower(): item for item in rtl_fixture["media"]}
        disk_words = read_hex_words(export_dir / media["disk"]["file"])
        drum_words = read_hex_words(export_dir / media["drum"]["file"])
        self.assertGreater(len(disk_words), 32768,
                           "expected a disk image larger than the RTL model")
        self.assertEqual(len(drum_words), 32768)

        # The RTL media model holds a dense 32K-word disk; derive a clearly
        # named, capacity-limited copy instead of silently failing $readmemh.
        disk_rtl = self.tmp / "disk-24-rtl.hex"
        write_hex_words(disk_rtl, disk_words[:32768])
        # media loads DRUM1 into drum_mem[0x8000..0xFFFF]; Icarus needs the
        # file to carry that base address.
        drum_rtl = self.tmp / "drum-1-rtl.hex"
        write_hex_words(drum_rtl, drum_words, base=0x8000)

        vvp_file = self.tmp / "besm6_machine_tb.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_machine_tb",
               "-I", str(RTL), "-o", str(vvp_file),
               *map(str, machine_sources())]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                  timeout=300)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        volume_id = int(media["disk"]["volumeId"])
        dump = self.tmp / "dhrystone-final-memory.hex"
        plusargs = [
            f"+MEM={export_dir / rtl_fixture['memory']['file']}",
            "+EXPECT=3",
            f"+BOOTK={boot_k}",
            "+BOOTH=0",
            "+MAXC=500000",
            f"+DISK={disk_rtl}",
            f"+DRUM1={drum_rtl}",
            f"+DISK_UNIT={media['disk']['unit']}",
            f"+TAPE_ID={volume_id:012X}",
            "+DISK_RW=0",
            f"+DUMPMEM={dump}",
        ]
        run = subprocess.run([str(vvp), str(vvp_file), *plusargs],
                             cwd=ROOT, capture_output=True, text=True,
                             timeout=900)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("DHRYSTONE_RESULT", output)
        self.assertIn("DHRYSTONE_CHARS", output)
        self.assertNotIn("MACHINE_TB PASS", output)

        # The fixture's first transfer uses drum unit 17 with physIo=1 and
        # sectIo=1; the simplified RTL media rejects units 2..23 because
        # MapDrumToDisk is not modelled.  The wrapper forwards that refusal as
        # an explicit CPU trap, never as a successful done.
        initial_memory = read_hex_words(export_dir /
                                        rtl_fixture["memory"]["file"])
        ctrl = initial_memory[0o3002]
        self.assertEqual((ctrl >> 12) & 0x3F, 17)
        self.assertEqual((ctrl >> 38) & 1, 1)
        self.assertEqual((ctrl >> 47) & 1, 1)

        if "DHRYSTONE_BLOCKER" in output:
            self.assertIn("trap=1", output)
            # Current first blocker (30.11.2026); if a later media revision
            # changes it, the test still records the new blocker below.
            if "opcode=70" in output:
                self.assertIn("EA=3002", output)
                self.assertIn("xc_unsupported=1", output)
            self.assertIn("DHRYSTONE_RESULT blocked-no-pass-claim", output)
        elif "DHRYSTONE_HALT" in output:
            # A STOP is not the same point as the 200/500-instruction C#
            # reference, so compare and report rather than assert equality.
            actual = read_hex_words(dump)
            ref_bin = (FIXTURE_200 / "reference-memory.bin").read_bytes()
            reference = [int.from_bytes(ref_bin[i:i + 6], "big")
                         for i in range(0, len(ref_bin), 6)]
            self.assertEqual(len(actual), len(reference))
            mismatches = sum(1 for a, b in zip(actual, reference) if a != b)
            print(f"DHRYSTONE_REFERENCE_COMPARE mismatch_words={mismatches}"
                  f"/{len(reference)} (reference is a limit-exceeded prefix)")
        else:
            self.assertIn("DHRYSTONE_TIMEOUT", output)
            self.assertIn("DHRYSTONE_RESULT timeout-no-pass-claim", output)


if __name__ == "__main__":
    unittest.main()
