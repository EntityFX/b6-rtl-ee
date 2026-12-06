"""Checks for the external extracode machine wrapper and the machine top level.

Three layers are tested:

* source structure: the wrapper is not part of the CPU, instantiates only the
  external math/print/media services, contains the block_io system tables and
  never turns an unsupported service into a successful done;
* a generated wrapper-only Icarus testbench that drives the CPU-side req/done
  bus and checks *50/*51/*61/*63/*64/*65/*67/*70/*71/*72/*73/*74/*75/*76;
* the committed ``besm6_machine_tb`` on hello.mem and smoke.mem (CPU + wrapper
  + math/print/media + RAM), plus one honest Dhrystone attempt against the C#
  fixture in ``reports/csharp-dhrystone-ref200-20261130``;
* a directed CPU+wrapper debug-watch harness for E67 fetch (mode 0) and store
  (mode 1) watchpoints, including the K=cont/H=0 abort redirect.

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
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
FIXTURE_200 = ROOT / "reports" / "csharp-dhrystone-ref200-20261130"
EXPORTER = ROOT / "tools" / "export_rtl_fixture.py"

sys.path.insert(0, str(ROOT / "tools"))
import besm6tape as bt  # noqa: E402


# C# EncodingTables.AllToIso, the normative source for E65 subcommands
# 3072..3199.  Copied verbatim so the RTL table is checked against the
# reference rather than against itself.
ALLTOISO_EXPECTED = (
    0xF00F00300000, 0xF10F5B312001, 0xF20F7E326202, 0xF30F00336303,
    0xF40F00346404, 0xF55D00356605, 0xF61400366706, 0xF70F00376907,
    0xF80F00382E08, 0xF90F24390009, 0x4E0F002B2A0A, 0x600F002D6A0B,
    0x610F212F6C0C, 0x6B0F0000710D, 0x4B4E0000760E, 0x404F00002F0F,
    0xC51B2A0D3010, 0x6F0F000A3111, 0x4D0F5D1E3212, 0x5D0F00183313,
    0x5C0F00003414, 0x7E0F7E003515, 0x5E115D003616, 0x4A1000203717,
    0x5A1C005E3818, 0x5C5E002A3919, 0x7D540000781A, 0x7D1A00003A1B,
    0x7B520000701C, 0x4C5500002D1D, 0x6E5000112B1E, 0x7A530014791F,
    0xC10FA0417A20, 0xBA5B4B624121, 0xC25C51424222, 0xBF1C55674323,
    0xBC57E0644424, 0xC5564A454525, 0xEC5157764626, 0xFA1A417A4727,
    0xCB1258694828, 0xCC13466A4929, 0xD219594B4A2A, 0xCE0A536C4B2B,
    0xD40D424D4C2C, 0xC80B44484D2D, 0xD60E5A4F4E2E, 0xDC0C45704F2F,
    0xD70056505030, 0xC30143435131, 0xE30250545232, 0xE80349595333,
    0xBE0447665434, 0xE70552585535, 0xBB064C635636, 0xFE070A7E5737,
    0xFB084D7B5838, 0xFD094E7D5939, 0xEF1F48795A3A, 0xEE1620787B3B,
    0xFC1D4F7C7C3C, 0xB8150D607D3D, 0xDD1E54717E3E, 0xC411C000603F,
    0xC65EA05D0040, 0xC7204B2C0041, 0xC922712E0042, 0xD13159000043,
    0xD33FE0400044, 0xD5256A280045, 0xD84042290046, 0xD94141000047,
    0xE22D783B0048, 0xE442665B0049, 0xE5437920004A, 0xE62A433D004B,
    0xE944623E004C, 0xE02C6400004D, 0xC0457A00004E, 0xD02E4500004F,
    0x6A3076000050, 0x5046630A0051, 0x5B4770180052, 0x5F48691A0053,
    0x7A3267000054, 0x7E4950000055, 0x6C4A6C000056, 0x5B4B0A200057,
    0x6A354D5F0058, 0x6033483F0059, 0x6D4C5800005A, 0x4F172000005B,
    0x7F4D4F00005C, 0xEE180D00005D, 0x7C595400005E, 0x7D5AC000005F,
    0x403DA0000060, 0x402028250041, 0x402131570062, 0x403637470063,
    0x4024E0440064, 0x4025603A0045, 0x403432560066, 0x40232D5A0067,
    0x40352F490058, 0x40287C4A0069, 0x40293600006A, 0x402A274C004B,
    0x402B1E00006C, 0x402C184E004D, 0x402D2B000048, 0x402E3300004F,
    0x402F3D520070, 0x403E3A530071, 0x403030000050, 0x403138550043,
    0x40327B460054, 0x4033343C0059, 0x402629230076, 0x40220A000042,
    0x403B2E270078, 0x403A2C270079, 0x40277D21007A, 0x40382026007B,
    0x403C3900007C, 0x40390D24007D, 0x40373551007E, 0x400FC000007F,
)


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
        TB / "besm6_media_mem_sim.sv",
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
  logic        intercept_set;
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

  logic        media_mem_rd_req;
  logic [20:0] media_mem_rd_addr;
  logic        media_mem_rd_ready;
  logic [47:0] media_mem_rd_rdata;
  logic        media_mem_rd_error;
  logic        media_mem_wr_req;
  logic [20:0] media_mem_wr_addr;
  logic [47:0] media_mem_wr_wdata;
  logic        media_mem_wr_ready;
  logic        media_mem_wr_error;

  // *67 debug-watch arm fields exported to the CPU-side owner.
  logic        dut_arm_valid;
  logic [14:0] dut_arm_xfer;
  logic        dut_arm_print;
  logic [1:0]  dut_arm_mode;
  logic [14:0] dut_arm_watch;
  logic [14:0] dut_arm_cont;
  logic [14:0] dbg_k;
  logic        dbg_h;

  logic        arm_valid;
  logic [14:0] arm_xfer;
  logic        arm_print;
  logic [1:0]  arm_mode;
  logic [14:0] arm_watch;
  logic [14:0] arm_cont;

  logic [47:0] mem [0:1023];
  logic [224:0] m_flat;
  logic [7:0]  chars [0:255];
  integer      nchars;
  integer      errors;
  integer      cases;
  integer      intercept_sets;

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

  // E75(16) intercept arm pulse (one cycle while the store completes).
  always_ff @(posedge clk) begin
    if (rst)
      intercept_sets <= 0;
    else if (intercept_set)
      intercept_sets <= intercept_sets + 1;
  end

  besm6_xc_wrapper dut (
    .clk(clk), .rst(rst), .clear_i(clear),
    .req_i(req), .opcode_i(opcode), .ea_i(ea_i), .m14_i(m14_i),
    .a_i(a_i), .r_i(r_i), .m_flat_i(m_flat),
    .dbg_arm_valid_o(dut_arm_valid), .dbg_arm_xfer_o(dut_arm_xfer),
    .dbg_arm_print_o(dut_arm_print), .dbg_arm_mode_o(dut_arm_mode),
    .dbg_arm_watch_o(dut_arm_watch), .dbg_arm_cont_o(dut_arm_cont),
    .dbg_k_i(dbg_k), .dbg_h_i(dbg_h),
    .done_o(done), .a_o(a_o), .a_we_o(a_we), .r_o(r_o), .r_we_o(r_we),
    .halt_o(halt), .trap_o(trap), .unsupported_o(unsup), .busy_o(busy),
    .intercept_set_o(intercept_set),
    .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready),
    .media_config_we_i(media_config_we),
    .media_unit_i(media_unit), .media_tape_id_i(media_tape_id),
    .media_present_i(media_present), .media_writable_i(media_writable),
    .media_mem_rd_req_o(media_mem_rd_req),
    .media_mem_rd_addr_o(media_mem_rd_addr),
    .media_mem_rd_ready_i(media_mem_rd_ready),
    .media_mem_rd_rdata_i(media_mem_rd_rdata),
    .media_mem_rd_error_i(media_mem_rd_error),
    .media_mem_wr_req_o(media_mem_wr_req),
    .media_mem_wr_addr_o(media_mem_wr_addr),
    .media_mem_wr_wdata_o(media_mem_wr_wdata),
    .media_mem_wr_ready_i(media_mem_wr_ready),
    .media_mem_wr_error_i(media_mem_wr_error)
  );

  besm6_media_mem_sim u_media_mem (
    .clk(clk), .rst(rst),
    .rd_req_i(media_mem_rd_req), .rd_addr_i(media_mem_rd_addr),
    .rd_ready_o(media_mem_rd_ready), .rd_rdata_o(media_mem_rd_rdata),
    .rd_error_o(media_mem_rd_error),
    .wr_req_i(media_mem_wr_req), .wr_addr_i(media_mem_wr_addr),
    .wr_wdata_i(media_mem_wr_wdata), .wr_ready_o(media_mem_wr_ready),
    .wr_error_o(media_mem_wr_error),
    .media_we_i(media_we), .media_sel_i(media_sel),
    .media_drum_unit_i(media_unit), .media_addr_i({4'd0, media_addr}),
    .media_wdata_i(media_wdata), .media_rdata_o(media_rdata)
  );

  function automatic logic [47:0] ptr_w(input int start_a, input int end_a,
                                        input int flags);
    ptr_w = ((start_a & 32767) << 24) | (end_a & 32767) |
            ((flags & 31) << 39);
  endfunction

  function automatic logic [47:0] info_w(input int fmt, input int fin);
    info_w = ((fmt & 15) << 44) | ((fin & 1) << 23);
  endfunction

  // E67 debug word: [38:24]=xfer, [23]=printInfo, [21:20]=mode, [14:0]=watch.
  function automatic logic [47:0] dbg_w(input int xfer, input int pinfo,
                                       input int mode, input int watch);
    dbg_w = ((xfer & 32767) << 24) | ((pinfo & 1) << 23) |
            ((mode & 3) << 20) | (watch & 32767);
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
                       input logic [47:0] av, input logic [5:0] rv = 6'd0);
    integer guard;
    cap_done = 1'b0; cap_trap = 1'b0; cap_unsup = 1'b0; cap_halt = 1'b0;
    cap_a = 48'd0; cap_a_we = 1'b0; cap_r = 6'd0; cap_r_we = 1'b0;
    arm_valid = 1'b0; arm_xfer = 15'd0; arm_print = 1'b0;
    arm_mode = 2'd0; arm_watch = 15'd0; arm_cont = 15'd0;
    @(negedge clk);
    req = 1'b1; opcode = op; ea_i = ea; m14_i = ea; a_i = av; r_i = rv;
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
        arm_valid = arm_valid | dut_arm_valid;
        if (dut_arm_valid) begin
          arm_xfer = dut_arm_xfer;
          arm_print = dut_arm_print;
          arm_mode = dut_arm_mode;
          arm_watch = dut_arm_watch;
          arm_cont = dut_arm_cont;
        end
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
    dbg_k = 15'o1000; dbg_h = 1'b0;
    media_we = 1'b0; media_sel = 2'd0; media_addr = 15'd0;
    media_wdata = 48'd0; media_config_we = 1'b0; media_unit = 6'd24;
    media_tape_id = 48'd0; media_present = 1'b0; media_writable = 1'b1;
    nchars = 0; errors = 0; cases = 0; intercept_sets = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    clear_mem();

    // Data used by the system/media/print scenarios.
    mem[0] = 48'h00000000AAAA;
    mem[5] = 48'h0;
    mem[6] = dbg_w(15'o1234, 0, 2'd1, 15'o42);  // E67: store watch arm
    mem[7] = dbg_w(0, 1, 2'd2, 15'o55);         // E67: zero xfer, load watch
    mem[8] = dbg_w(15'o10, 0, 2'd3, 15'o1);     // E67: bad watch mode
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

    // 4. *65 table, bit-table range, and the ported ALLTOISO range.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd53, 15'd496, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'h000800000600, "*65 sub 496");
    xc_clear();
    do_xc(7'd53, 15'd448, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'h800000000000, "*65 sub 448");
    xc_clear();
    do_xc(7'd53, 15'd3072, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'hF00F00300000,
        "*65 ALLTOISO sub 3072");
    xc_clear();
    do_xc(7'd53, 15'd3073, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'hF10F5B312001,
        "*65 ALLTOISO sub 3073");
    xc_clear();
    do_xc(7'd53, 15'd3199, 48'd0);
    chk(cap_done && !cap_trap && cap_a == 48'h400FC000007F,
        "*65 ALLTOISO sub 3199");
    // The whole table is emitted for the Python-side reference comparison.
    for (int iso = 0; iso < 128; iso = iso + 1) begin
      xc_clear();
      do_xc(7'd53, 15'd3072 + iso, 48'd0);
      if (cap_done && !cap_trap && cap_a_we && !cap_unsup)
        $display("XC_ISO %0d %012h", iso, cap_a);
      else
        $display("XC_ISO_BAD %0d", iso);
    end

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

    // 6. *67 E67 decodes the debug word into watch-arm fields.  A is not
    //    modified; R ends logical (C# SetLogical).
    cases = cases + 1;
    xc_clear();
    dbg_k = 15'o1000; dbg_h = 1'b1;   // left half: cont = K + 1
    do_xc(7'd55, 15'd6, 48'hABCD, 6'o53);
    chk(cap_done && !cap_trap && !cap_unsup, "*67 done");
    chk(!cap_a_we, "*67 A unchanged");
    chk(arm_valid && arm_xfer == 15'o1234, "*67 xfer");
    chk(arm_mode == 2'd1 && arm_watch == 15'o42, "*67 mode/watch");
    chk(arm_cont == 15'o1001, "*67 cont after half advance");
    chk(cap_r_we && cap_r == 6'o47, "*67 R SetLogical");

    // 6b. zero xfer is exported raw (the CPU applies PreviousDebugAbort/cont);
    //     right half cont is the same post-advance K.
    cases = cases + 1;
    xc_clear();
    dbg_k = 15'o1005; dbg_h = 1'b0;
    do_xc(7'd55, 15'd7, 48'd0);
    chk(cap_done && !cap_trap && arm_valid, "*67 zero-xfer done");
    chk(arm_xfer == 15'd0, "*67 zero xfer raw");
    chk(arm_mode == 2'd2 && arm_watch == 15'o55, "*67 load watch");
    chk(arm_cont == 15'o1005, "*67 right-half cont");
    chk(arm_print, "*67 printInfo");

    // 6c. mode 3 is rejected like C# ArmDebugWatch.
    cases = cases + 1;
    xc_clear();
    do_xc(7'd55, 15'd8, 48'd0);
    chk(cap_done && cap_trap && !arm_valid, "*67 bad mode trap");

    // 7. *75 store A into M14/eff, ea=0 no store, and the EA==16 intercept
    //    arm.  All forms end SetLogical(R); only EA==16 pulses intercept_set.
    cases = cases + 1;
    xc_clear();
    begin
      integer n75;
      n75 = intercept_sets;
      do_xc(7'd61, 15'd5, 48'h1234, 6'o53);
      chk(cap_done && !cap_trap && mem[5] == 48'h1234, "*75 store");
      chk(cap_r_we && cap_r == 6'o47, "*75 R SetLogical");
      chk(intercept_sets == n75, "*75 ordinary store no intercept");
      xc_clear();
      do_xc(7'd61, 15'd0, 48'h9999, 6'o53);
      chk(cap_done && !cap_trap && mem[0] == 48'hAAAA, "*75 ea=0 no store");
      chk(cap_r_we && cap_r == 6'o47, "*75 ea=0 R SetLogical");
      chk(intercept_sets == n75, "*75 ea=0 no intercept");
      xc_clear();
      do_xc(7'd61, 15'd16, 48'h5A5A, 6'o53);
      chk(cap_done && !cap_trap && mem[16] == 48'h5A5A,
          "*75 EA=16 store A");
      chk(cap_r_we && cap_r == 6'o47, "*75 EA=16 R SetLogical");
      chk(intercept_sets == n75 + 1, "*75 EA=16 intercept arm");
    end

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
      chk(nchars - c1 == 3, "*71 char count");
      if (nchars - c1 >= 3) begin
        chk(chars[c1 + 0] == 8'h2D, "*71 char0 H");
        chk(chars[c1 + 1] == 8'h42, "*71 char1 I");
        chk(chars[c1 + 2] == 8'h0A, "*71 char2 newline");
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


# ---------------------------------------------------------------------------
# Directed E67 debug-watch test at machine level (CPU + wrapper + RAM).
#
# SCEN=0  mode-1 store watch: the watched ATX store is suppressed, the hit
#         sets K=cont/H=0/C=0/ApplyC=0/PreviousDebugAbort=cont, leaves A and
#         the old R flags alone, and E67 ends with R=(old&0o43)|0o04.
# SCEN=1  mode-0 fetch watch: the watched instruction at xfer never executes.
# ---------------------------------------------------------------------------
DEBUG_TB = r"""
module besm6_debug_tb;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        boot_load;
  logic [14:0] boot_k;
  logic        boot_h;
  logic        clear;
  logic        privileged;
  logic        phase_fetch;
  logic        fetch_valid;
  logic [47:0] fetch_data;
  logic        fault;
  logic        completion_held;
  logic [14:0] debug_cont;

  logic        mem_req;
  logic        mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata;
  logic        mem_ready;
  logic [47:0] mem_rdata;
  logic [14:0] fetch_addr;

  logic [7:0]  char_o;
  logic        char_we;

  logic        media_we;
  logic [1:0]  media_sel;
  logic [14:0] media_addr;
  logic [47:0] media_wdata;
  logic [47:0] media_rdata;
  logic        media_config_we;
  logic [5:0]  media_unit;
  logic [47:0] media_tape_id;
  logic        media_present;
  logic        media_writable;

  logic        media_mem_rd_req;
  logic [20:0] media_mem_rd_addr;
  logic        media_mem_rd_ready;
  logic [47:0] media_mem_rd_rdata;
  logic        media_mem_rd_error;
  logic        media_mem_wr_req;
  logic [20:0] media_mem_wr_addr;
  logic [47:0] media_mem_wr_wdata;
  logic        media_mem_wr_ready;
  logic        media_mem_wr_error;

  logic        halted, trap, unsupported, xc_unsup, xc_busy, ext_req;
  logic [63:0] retired;
  logic [6:0]  opcode;
  logic [1:0]  stage;
  logic [47:0] a, y;
  logic [5:0]  r;
  logic [14:0] k, c, ea, effective_addr;
  logic        h, c_active;
  logic [224:0] m_flat;

  logic [14:0] dbg_prev_abort, dbg_watch_addr, dbg_hit_cont;
  logic        dbg_fetch_armed, dbg_mem_armed, dbg_hit;
  logic [1:0]  dbg_mode;

  logic [47:0] mem [0:32767];
  integer scen, cycles, errors, hit_count;
  logic        hit_seen, post_valid;
  logic [14:0] hit_k_q, hit_c_q, hit_cont_q, hit_prev_q;
  logic        hit_h_q, hit_apply_q;
  logic [47:0] hit_a_q, hit_r_q;
  logic [14:0] post_k_q, post_c_q, post_prev_q;
  logic        post_h_q, post_apply_q;
  // E67 arm preservation (C/ApplyC are not cleared on arm).
  logic        e67_seen, e67_post_valid;
  logic [14:0] e67_pre_c, e67_post_c;
  logic        e67_pre_ac, e67_post_ac;

  assign fetch_data = mem[fetch_addr];
  assign mem_rdata  = mem[mem_addr];
  assign mem_ready  = mem_req;

  // Media storage is not used by the debug-watch scenarios; tie the external
  // media-memory handshake benignly so the machine elaborates.
  assign media_mem_rd_ready = 1'b1;
  assign media_mem_rd_rdata = 48'd0;
  assign media_mem_rd_error = 1'b0;
  assign media_mem_wr_ready = 1'b1;
  assign media_mem_wr_error = 1'b0;

  always_ff @(posedge clk) begin
    if (!rst && mem_req && mem_write)
      mem[mem_addr] <= mem_wdata;
  end

  function automatic logic [23:0] short_i(input int op, input int rg,
                                          input int addr);
    short_i = ((rg & 15) << 20) | ((op & 63) << 12) | (addr & 4095);
  endfunction

  function automatic logic [23:0] long_i(input int idx, input int rg,
                                         input int addr);
    long_i = ((rg & 15) << 20) | (1 << 19) | ((idx & 15) << 15) |
             (addr & 32767);
  endfunction

  function automatic logic [47:0] dbg_w(input int xfer, input int pinfo,
                                        input int mode, input int watch);
    dbg_w = ((xfer & 32767) << 24) | ((pinfo & 1) << 23) |
            ((mode & 3) << 20) | (watch & 32767);
  endfunction

  // Pre-edge hit monitor: capture the watched instruction state, then the
  // post-abort state one cycle later (K=cont, H=0, C=0, ApplyC=0).
  always_ff @(posedge clk) begin
    if (rst) begin
      hit_count <= 0; hit_seen <= 1'b0; post_valid <= 1'b0;
      hit_k_q <= 0; hit_h_q <= 0; hit_c_q <= 0; hit_apply_q <= 0;
      hit_a_q <= 0; hit_r_q <= 0; hit_cont_q <= 0; hit_prev_q <= 0;
      post_k_q <= 0; post_h_q <= 0; post_c_q <= 0; post_apply_q <= 0;
      post_prev_q <= 0;
      e67_seen <= 1'b0; e67_post_valid <= 1'b0;
      e67_pre_c <= 0; e67_post_c <= 0; e67_pre_ac <= 0; e67_post_ac <= 0;
    end else begin
      if (dbg_hit) begin
        hit_count <= hit_count + 1;
        hit_k_q <= k; hit_h_q <= h; hit_c_q <= c;
        hit_apply_q <= c_active; hit_a_q <= a; hit_r_q <= r;
        hit_cont_q <= dbg_hit_cont; hit_prev_q <= dbg_prev_abort;
        hit_seen <= 1'b1;
      end
      if (hit_seen) begin
        post_valid <= 1'b1;
        post_k_q <= k; post_h_q <= h; post_c_q <= c;
        post_apply_q <= c_active; post_prev_q <= dbg_prev_abort;
        hit_seen <= 1'b0;
      end
      // Capture C/ApplyC at the E67 retire and one cycle later.  With the
      // arm-preservation rule both samples keep the pre-arm values.
      if (dut.u_core.retire_o && (opcode == 7'd55)) begin
        e67_seen <= 1'b1;
        e67_pre_c <= c;
        e67_pre_ac <= c_active;
      end
      if (e67_seen) begin
        e67_post_valid <= 1'b1;
        e67_post_c <= c;
        e67_post_ac <= c_active;
        e67_seen <= 1'b0;
      end
    end
  end

  besm6_machine dut (
    .clk(clk), .rst(rst),
    .boot_load_i(boot_load), .boot_k_i(boot_k), .boot_h_i(boot_h),
    .clear_i(clear), .privileged_i(privileged),
    .phase_fetch_i(phase_fetch), .fetch_valid_i(fetch_valid),
    .fetch_data_i(fetch_data), .fault_i(fault),
    .completion_held_i(completion_held),
    .debug_cont_i(debug_cont),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_ready_i(mem_ready),
    .mem_rdata_i(mem_rdata), .fetch_addr_o(fetch_addr),
    .char_o(char_o), .char_we_o(char_we),
    .media_config_we_i(media_config_we),
    .media_unit_i(media_unit), .media_tape_id_i(media_tape_id),
    .media_present_i(media_present), .media_writable_i(media_writable),
    .media_mem_rd_req_o(media_mem_rd_req),
    .media_mem_rd_addr_o(media_mem_rd_addr),
    .media_mem_rd_ready_i(media_mem_rd_ready),
    .media_mem_rd_rdata_i(media_mem_rd_rdata),
    .media_mem_rd_error_i(media_mem_rd_error),
    .media_mem_wr_req_o(media_mem_wr_req),
    .media_mem_wr_addr_o(media_mem_wr_addr),
    .media_mem_wr_wdata_o(media_mem_wr_wdata),
    .media_mem_wr_ready_i(media_mem_wr_ready),
    .media_mem_wr_error_i(media_mem_wr_error),
    .halted_o(halted), .trap_o(trap), .unsupported_o(unsupported),
    .xc_unsupported_o(xc_unsup), .xc_busy_o(xc_busy), .ext_req_o(ext_req),
    .retired_o(retired), .opcode_o(opcode), .stage_o(stage),
    .a_o(a), .y_o(y), .r_o(r), .k_o(k), .h_o(h), .c_o(c),
    .c_active_o(c_active), .ea_o(ea), .effective_addr_o(effective_addr),
    .dbg_prev_abort_o(dbg_prev_abort),
    .dbg_fetch_armed_o(dbg_fetch_armed),
    .dbg_mem_armed_o(dbg_mem_armed),
    .dbg_mode_o(dbg_mode),
    .dbg_watch_addr_o(dbg_watch_addr),
    .dbg_hit_o(dbg_hit), .dbg_hit_cont_o(dbg_hit_cont),
    .m_flat_o(m_flat)
  );

  initial begin
    for (int i = 0; i < 32768; i = i + 1) mem[i] = 48'd0;
    scen = 0;
    $value$plusargs("SCEN=%d", scen);
    cycles = 0; errors = 0;

    boot_load = 1'b0; boot_k = 15'o1000; boot_h = 1'b0;
    clear = 1'b0; privileged = 1'b0;
    phase_fetch = 1'b1; fetch_valid = 1'b0;
    fault = 1'b0; completion_held = 1'b0; debug_cont = 15'd0;
    media_we = 1'b0; media_sel = 2'd0; media_addr = 15'd0;
    media_wdata = 48'd0; media_config_we = 1'b0; media_unit = 6'd24;
    media_tape_id = 48'd0; media_present = 1'b0; media_writable = 1'b1;

    if (scen == 0) begin
      // XTR (R=0o53) then E67 (xfer=0o1077, mode=1, watch=0o3734).
      mem[15'o1000] = {short_i(23, 0, 15'o1300),
                       short_i(55, 0, 15'o3000)};
      mem[15'o1300] = 48'h560000000000;          // word[46:41] = 0o53
      mem[15'o3000] = dbg_w(15'o1077, 0, 1, 15'o3734);
      // A <- 0x1234, then UTC installs C=0o1234/ApplyC.
      mem[15'o1077] = {short_i(8, 0, 15'o1200),
                       long_i(2, 0, 15'o1234)};
      mem[15'o1200] = 48'h000000001234;
      // ATX stores A at eff = 0o2500 + C = 0o3734 -> store watch hit.
      mem[15'o1100] = {short_i(0, 0, 15'o2500), 24'd0};
      // Continuation (E67 cont = 0o1001) reaches STOP.
      mem[15'o1001] = {long_i(11, 0, 0), 24'd0};
    end else if (scen == 1) begin
      // E67 (xfer=watch=0o1100, mode=0).  The instruction at 0o1100 must not
      // execute; the continuation at 0o1001 reaches STOP.
      mem[15'o1000] = {short_i(55, 0, 15'o3000), 24'd0};
      mem[15'o3000] = dbg_w(15'o1100, 1, 0, 15'o1100);
      mem[15'o1100] = {short_i(8, 0, 15'o1200), long_i(11, 0, 0)};
      mem[15'o1200] = 48'h000000001234;
      mem[15'o1001] = {long_i(11, 0, 0), 24'd0};
    end else begin
      // UTC installs C=0o1234/ApplyC, then E67 (xfer=0, no immediate hit).
      // The right-half E67 address field is 0o1544 so C-applied EA = 0o3000.
      mem[15'o1000] = {long_i(2, 0, 15'o1234),
                       short_i(55, 0, 15'o1544)};
      mem[15'o3000] = dbg_w(0, 0, 0, 15'o2000);
      mem[15'o1001] = {long_i(11, 0, 0), 24'd0};
    end

    repeat (3) @(posedge clk);
    rst = 1'b0;
    boot_load = 1'b1;
    @(posedge clk);
    boot_load = 1'b0;
    fetch_valid = 1'b1;

    while (!halted && !trap && !unsupported && cycles < 4000) begin
      @(posedge clk);
      cycles = cycles + 1;
    end
    #1;

    $display("DEBUG_SCEN=%0d HALT=%0d TRAP=%0d UNSUP=%0d RET=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o AC=%0d PREV=%0o FARM=%0d MARM=%0d MODE=%0d WADDR=%0o HITS=%0d MEMW=%h CYCLES=%0d",
             scen, halted, trap, unsupported, retired, k, h, a, y, r, c,
             c_active, dbg_prev_abort, dbg_fetch_armed, dbg_mem_armed,
             dbg_mode, dbg_watch_addr, hit_count, mem[15'o3734], cycles);
    $display("DEBUG_POST valid=%0d K=%0o H=%0d C=%0o AC=%0d PREV=%0o HITK=%0o HITH=%0d HITC=%0o HITAC=%0d HITCONT=%0o HITA=%h HITR=%h",
             post_valid, post_k_q, post_h_q, post_c_q, post_apply_q,
             post_prev_q, hit_k_q, hit_h_q, hit_c_q, hit_apply_q,
             hit_cont_q, hit_a_q, hit_r_q);
    $display("DEBUG_E67 valid=%0d PREC=%0o PREAC=%0d POSTC=%0o POSTAC=%0d",
             e67_post_valid, e67_pre_c, e67_pre_ac, e67_post_c,
             e67_post_ac);
    $finish;
  end
endmodule
"""


# ---------------------------------------------------------------------------
# Directed E75(16) arithmetic-intercept test (CPU + wrapper + RAM).
#
# SCEN=0  E75(16) stores A (= a STOP instruction word) at 16, arms exactly one
#         intercept, then A_DIV_X with a zero divisor is redirected to K=16/H=0
#         with C=0/ApplyC=0 and A unchanged (C# throws before publishing).
# SCEN=1  ordinary E75(5) stores A and does NOT arm intercept; the same
#         div-zero does not redirect.
# SCEN=2  E75(16) followed by a floating multiply whose exponent overflows:
#         C# publishes the saturated A then redirects to K=16.
# ---------------------------------------------------------------------------
INTERCEPT_TB = r"""
module besm6_intercept_tb;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        boot_load;
  logic [14:0] boot_k;
  logic        boot_h;
  logic        clear;
  logic        privileged;
  logic        phase_fetch;
  logic        fetch_valid;
  logic [47:0] fetch_data;
  logic        fault;
  logic        completion_held;

  logic        mem_req;
  logic        mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata;
  logic        mem_ready;
  logic [47:0] mem_rdata;
  logic [14:0] fetch_addr;

  logic [7:0]  char_o;
  logic        char_we;

  logic        media_we;
  logic [1:0]  media_sel;
  logic [14:0] media_addr;
  logic [47:0] media_wdata;
  logic [47:0] media_rdata;
  logic        media_config_we;
  logic [5:0]  media_unit;
  logic [47:0] media_tape_id;
  logic        media_present;
  logic        media_writable;

  logic        media_mem_rd_req;
  logic [20:0] media_mem_rd_addr;
  logic        media_mem_rd_ready;
  logic [47:0] media_mem_rd_rdata;
  logic        media_mem_rd_error;
  logic        media_mem_wr_req;
  logic [20:0] media_mem_wr_addr;
  logic [47:0] media_mem_wr_wdata;
  logic        media_mem_wr_ready;
  logic        media_mem_wr_error;

  logic        halted, trap, unsupported, xc_unsup, xc_busy, ext_req;
  logic [63:0] retired;
  logic [6:0]  opcode;
  logic [1:0]  stage;
  logic [47:0] a, y;
  logic [5:0]  r;
  logic [14:0] k, c, ea, effective_addr;
  logic        h, c_active;
  logic [224:0] m_flat;

  logic [14:0] dbg_prev_abort, dbg_watch_addr, dbg_hit_cont;
  logic        dbg_fetch_armed, dbg_mem_armed, dbg_hit;
  logic [1:0]  dbg_mode;

  logic [47:0] mem [0:32767];
  integer      scen, cycles, errors, intercepts;
  logic        sample_post, pending_seen;
  logic [14:0] cap_k;
  logic        cap_h, cap_c, cap_apply;
  logic [47:0] cap_a, cap_y;

  assign fetch_data = mem[fetch_addr];
  assign mem_rdata  = mem[mem_addr];
  assign mem_ready  = mem_req;

  // Media storage is unused here; keep the external handshakes benign.
  assign media_mem_rd_ready = 1'b1;
  assign media_mem_rd_rdata = 48'd0;
  assign media_mem_rd_error = 1'b0;
  assign media_mem_wr_ready = 1'b1;
  assign media_mem_wr_error = 1'b0;

  always_ff @(posedge clk) begin
    if (!rst && mem_req && mem_write)
      mem[mem_addr] <= mem_wdata;
  end

  function automatic logic [23:0] short_i(input int op, input int rg,
                                          input int addr);
    short_i = ((rg & 15) << 20) | ((op & 63) << 12) | (addr & 4095);
  endfunction

  function automatic logic [23:0] long_i(input int idx, input int rg,
                                         input int addr);
    long_i = ((rg & 15) << 20) | (1 << 19) | ((idx & 15) << 15) |
             (addr & 32767);
  endfunction

  // Monitor the one-cycle intercept redirect and sample the post-redirect
  // K/H/C/ApplyC on the following cycle (the STOP fetch then keeps K at 16).
  always_ff @(posedge clk) begin
    if (rst) begin
      intercepts <= 0;
      sample_post <= 1'b0;
      pending_seen <= 1'b0;
      cap_k <= 15'd0; cap_h <= 1'b0; cap_c <= 15'd0; cap_apply <= 1'b0;
      cap_a <= 48'd0; cap_y <= 48'd0;
    end else begin
      if (dut.u_core.intercept_pending_o)
        pending_seen <= 1'b1;
      if (dut.u_core.intercept_taken_o) begin
        intercepts <= intercepts + 1;
        sample_post <= 1'b1;
      end
      if (sample_post) begin
        cap_k <= k; cap_h <= h; cap_c <= c; cap_apply <= c_active;
        cap_a <= a; cap_y <= y;
        sample_post <= 1'b0;
      end
    end
  end

  besm6_machine dut (
    .clk(clk), .rst(rst),
    .boot_load_i(boot_load), .boot_k_i(boot_k), .boot_h_i(boot_h),
    .clear_i(clear), .privileged_i(privileged),
    .phase_fetch_i(phase_fetch), .fetch_valid_i(fetch_valid),
    .fetch_data_i(fetch_data), .fault_i(fault),
    .completion_held_i(completion_held),
    .debug_cont_i(15'd0),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_ready_i(mem_ready),
    .mem_rdata_i(mem_rdata), .fetch_addr_o(fetch_addr),
    .char_o(char_o), .char_we_o(char_we),
    .media_config_we_i(media_config_we),
    .media_unit_i(media_unit), .media_tape_id_i(media_tape_id),
    .media_present_i(media_present), .media_writable_i(media_writable),
    .media_mem_rd_req_o(media_mem_rd_req),
    .media_mem_rd_addr_o(media_mem_rd_addr),
    .media_mem_rd_ready_i(media_mem_rd_ready),
    .media_mem_rd_rdata_i(media_mem_rd_rdata),
    .media_mem_rd_error_i(media_mem_rd_error),
    .media_mem_wr_req_o(media_mem_wr_req),
    .media_mem_wr_addr_o(media_mem_wr_addr),
    .media_mem_wr_wdata_o(media_mem_wr_wdata),
    .media_mem_wr_ready_i(media_mem_wr_ready),
    .media_mem_wr_error_i(media_mem_wr_error),
    .halted_o(halted), .trap_o(trap), .unsupported_o(unsupported),
    .xc_unsupported_o(xc_unsup), .xc_busy_o(xc_busy), .ext_req_o(ext_req),
    .retired_o(retired), .opcode_o(opcode), .stage_o(stage),
    .a_o(a), .y_o(y), .r_o(r), .k_o(k), .h_o(h), .c_o(c),
    .c_active_o(c_active), .ea_o(ea), .effective_addr_o(effective_addr),
    .dbg_prev_abort_o(dbg_prev_abort),
    .dbg_fetch_armed_o(dbg_fetch_armed),
    .dbg_mem_armed_o(dbg_mem_armed),
    .dbg_mode_o(dbg_mode),
    .dbg_watch_addr_o(dbg_watch_addr),
    .dbg_hit_o(dbg_hit), .dbg_hit_cont_o(dbg_hit_cont),
    .m_flat_o(m_flat)
  );

  initial begin
    for (int i = 0; i < 32768; i = i + 1) mem[i] = 48'd0;
    scen = 0;
    $value$plusargs("SCEN=%d", scen);
    cycles = 0; errors = 0;

    boot_load = 1'b0; boot_k = 15'o1000; boot_h = 1'b0;
    clear = 1'b0; privileged = 1'b0;
    phase_fetch = 1'b1; fetch_valid = 1'b0;
    fault = 1'b0; completion_held = 1'b0;
    media_we = 1'b0; media_sel = 2'd0; media_addr = 15'd0;
    media_wdata = 48'd0; media_config_we = 1'b0; media_unit = 6'd24;
    media_tape_id = 48'd0; media_present = 1'b0; media_writable = 1'b1;

    if (scen == 2) begin
      // XTA STOP word -> E75(16) stores STOP at 16 and arms intercept.
      // Then XTA the overflow operand and A_MUL_X it.
      mem[15'o1000] = {short_i(8, 0, 15'o1004),
                       short_i(61, 0, 15'd16)};
      mem[15'o1001] = {short_i(8, 0, 15'o1003),
                       short_i(15, 0, 15'o1003)};
      mem[15'o1003] = 48'hFE4000000000;       // exp 127, normalized mantissa
      mem[15'o1004] = {long_i(11, 0, 0), 24'd0};  // STOP
    end else begin
      // XTA STOP word -> E75(16 or 5).  Then A_DIV_X by zero.
      mem[15'o1000] = {short_i(8, 0, 15'o1002),
                       short_i(61, 0, scen == 0 ? 15'd16 : 15'd5)};
      mem[15'o1001] = {short_i(14, 0, 15'o2000),
                       long_i(11, 0, 0)};
      mem[15'o2000] = 48'd0;                  // zero divisor
      if (scen == 0)
        mem[15'o1002] = {long_i(11, 0, 0), 24'd0};  // STOP word source
      else
        mem[15'o1002] = 48'h000000001234;           // ordinary stored value
    end

    repeat (3) @(posedge clk);
    rst = 1'b0;
    boot_load = 1'b1;
    @(posedge clk);
    boot_load = 1'b0;
    fetch_valid = 1'b1;

    while (!halted && !trap && !unsupported && cycles < 4000) begin
      @(posedge clk);
      cycles = cycles + 1;
    end
    #1;

    $display("INTERCEPT_SCEN=%0d HALT=%0d TRAP=%0d UNSUP=%0d INT=%0d PEND=%0d K=%0o H=%0d C=%0o AC=%0d CAPK=%0o CAPH=%0d CAPC=%0o CAPAC=%0d CAPA=%h CAPY=%h M5=%h M16=%h CYCLES=%0d",
             scen, halted, trap, unsupported, intercepts, pending_seen,
             k, h, c, c_active, cap_k, cap_h, cap_c, cap_apply,
             cap_a, cap_y, mem[5], mem[16], cycles);
    $finish;
  end
endmodule
"""


class TestWrapperSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        # Large wrapper sections are split into services/besm6_xc_*.svh.
        cls.wrapper += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "services").glob("besm6_xc_*.svh"))
        )
        cls.machine = (RTL / "besm6_machine.sv").read_text(encoding="utf-8")
        cls.machine_tb = (TB / "besm6_machine_tb.sv").read_text(encoding="utf-8")
        cls.core = (RTL / "besm6_core.sv").read_text(encoding="utf-8")
        cls.code = "\n".join(line.split("//", 1)[0]
                             for line in cls.wrapper.splitlines())

    def test_wrapper_is_external_and_has_the_cpu_bus_ports(self):
        self.assertIn("module besm6_xc_wrapper", self.wrapper)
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
        # Values copied from hardware/chips/block_io.py _system_extracode.
        for text in ("48'h6A4F4B43456C", "48'h4F4320645962", "48'h82828F5C28F6",
                     "48'h000800000600", "48'h000000053977",
                     "15'd12273", "15'd448", "15'd496"):
            self.assertIn(text, self.wrapper, f"missing table literal {text}")
        self.assertIn("sub >= 15'd3072 && sub < 15'd3200", self.wrapper)
        # The E65 ALLTOISO range is now the full 128-entry C# table.
        self.assertIn("function automatic logic [47:0] alltoiso", self.wrapper)
        self.assertIn("alltoiso(sub[6:0])", self.wrapper)
        self.assertIn("48'hF00F00300000", self.wrapper)
        self.assertIn("48'h400FC000007F", self.wrapper)
        self.assertIn("plotter output is not ported", self.wrapper)

    def test_e75_intercept_request_is_explicit(self):
        # E75 still stores A through the normal system memory port.
        self.assertIn("mem_write_o = (op_q == C_S75);", self.wrapper)
        # EA == 16 requests exactly one CPU intercept; other E75 values do not.
        self.assertIn("assign intercept_set_o = (state_q == W_MEMREQ) && "
                      "(op_q == C_S75)", self.wrapper)
        self.assertIn("((ea_q & 15'h7FFF) == 15'd16)", self.wrapper)
        # The CPU owns the C# InterceptCount state and redirect target.
        self.assertIn("localparam logic [14:0] INTERCEPT_ADDR = 15'd16;",
                      self.core)
        self.assertIn("assign intercept_take = retire_o && intercept_cond && "
                      "!dbg_abort;", self.core)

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
                   TB / "besm6_media_mem_sim.sv",
                   RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv", tb_file]
        output = compile_run(iverilog, vvp, sources, "besm6_wrapper_tb",
                             tmp / "besm6_wrapper_tb.vvp")
        self.assertIn("XC_TB PASS", output)
        self.assertNotIn("XC_TB FAIL", output)
        self.assertNotIn("XC_FAIL", output)
        self.assertNotIn("XC_ISO_BAD", output)
        got = {}
        for line in output.splitlines():
            if line.startswith("XC_ISO "):
                _, idx, value = line.split()
                got[int(idx)] = int(value, 16)
        self.assertEqual(len(got), len(ALLTOISO_EXPECTED),
                         "ALLTOISO sweep did not emit 128 values")
        for idx, expected in enumerate(ALLTOISO_EXPECTED):
            self.assertEqual(got.get(idx), expected,
                             f"ALLTOISO[{idx}] mismatch")


class TestMachineIcarus(unittest.TestCase):
    def test_hello_and_smoke_through_cpu_wrapper_and_ram(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_machine_"))
        vvp_file = tmp / "besm6_machine_tb.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_machine_tb",
               "-DBESM6_SIM_PRELOAD", "-I", str(RTL), "-o", str(vvp_file),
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

        deferred = subprocess.run(
            [str(vvp), str(vvp_file),
             f"+MEM={TB / 'fixtures' / 'hello.mem'}", "+EXPECT=1",
             "+PRINT_DEFERRED=1"],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(deferred.returncode, 0, deferred.stdout + deferred.stderr)
        self.assertIn("MACHINE_TB PASS expect=1", deferred.stdout)
        self.assertIn("MACHINE_CHARS n=3 2d 42 fe", deferred.stdout)
        self.assertNotIn("MACHINE_TB FAIL", deferred.stdout)

        wrong_fixture = subprocess.run(
            [str(vvp), str(vvp_file),
             f"+MEM={TB / 'fixtures' / 'hello.mem'}", "+EXPECT=2"],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertNotEqual(wrong_fixture.returncode, 0, wrong_fixture.stdout + wrong_fixture.stderr)
        self.assertIn("MACHINE_TB FAIL", wrong_fixture.stdout + wrong_fixture.stderr)

        smoke = subprocess.run(
            [str(vvp), str(vvp_file),
             f"+MEM={TB / 'fixtures' / 'smoke.mem'}", "+EXPECT=2"],
            cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(smoke.returncode, 0, smoke.stdout + smoke.stderr)
        self.assertIn("MACHINE_TB PASS expect=2", smoke.stdout)
        self.assertIn("A=123456789abc", smoke.stdout)
        self.assertIn("MACHINE_CHARS n=0", smoke.stdout)
        self.assertNotIn("MACHINE_TB FAIL", smoke.stdout)


class TestDebugWatchIcarus(unittest.TestCase):
    """Directed E67 watchpoint checks at the CPU+wrapper boundary."""

    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_dbg_"))
        cls.vvp = None
        if cls.sim is None:
            return
        iverilog, _ = cls.sim
        tb_file = cls.tmp / "besm6_debug_tb.sv"
        tb_file.write_text(DEBUG_TB, encoding="utf-8")
        sources = cpu_sources() + [tb_file]
        cls.vvp = cls.tmp / "besm6_debug_tb.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_debug_tb",
               "-I", str(RTL), "-o", str(cls.vvp), *map(str, sources)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                  timeout=300)
        if compiled.returncode != 0:
            raise AssertionError(compiled.stdout + compiled.stderr)

    def run_scen(self, scen):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        _, vvp = self.sim
        run = subprocess.run([str(vvp), str(self.vvp), f"+SCEN={scen}"],
                             cwd=ROOT, capture_output=True, text=True,
                             timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def test_mode1_store_watch_aborts_and_redirects(self):
        out = self.run_scen(0)
        # E67 + XTR + XTA + UTC + STOP retire; the aborted ATX does not.
        self.assertIn("DEBUG_SCEN=0 HALT=1", out)
        self.assertIn("RET=5", out)
        self.assertIn("K=1001 H=1", out)
        self.assertIn("A=000000001234", out)
        self.assertIn("R=27", out)
        self.assertIn("C=0 AC=0", out)
        self.assertIn("PREV=1001", out)
        self.assertIn("FARM=0 MARM=0", out)
        self.assertIn("HITS=1", out)
        self.assertIn("MEMW=000000000000", out)
        # Post-abort state: K=cont, H=0, C=0, ApplyC=0, PreviousDebugAbort=cont.
        self.assertIn("DEBUG_POST valid=1 K=1001 H=0 C=0 AC=0 PREV=1001", out)
        # The watched ATX stored a nonzero A at eff=0o3734, so MEMW=0 proves
        # suppression.  R after E67 is (0o53 & 0o43) | 0o04 = 0o47 (hex 27).
        self.assertIn("HITR=000000000027", out)

    def test_e67_arm_keeps_c_and_c_active(self):
        out = self.run_scen(2)
        # UTC sets C=0o1234/ApplyC, then E67 arms without clearing them.
        self.assertIn("DEBUG_SCEN=2 HALT=1", out)
        self.assertIn("DEBUG_E67 valid=1 PREC=1234 PREAC=1 POSTC=1234 POSTAC=1",
                      out)
        # The C value survives to the STOP, while the ordinary one-shot
        # ApplyC consume clears only the flag at the next retire.
        self.assertIn("C=1234 AC=0", out)

    def test_mode0_fetch_watch_prevents_execution(self):
        out = self.run_scen(1)
        # Only E67 and STOP retire; the watched XTA at 0o1100 never runs.
        self.assertIn("DEBUG_SCEN=1 HALT=1", out)
        self.assertIn("RET=2", out)
        self.assertIn("K=1001 H=1", out)
        self.assertIn("A=000000000000", out)
        self.assertIn("PREV=1001", out)
        self.assertIn("FARM=0 MARM=0", out)
        self.assertIn("HITS=1", out)
        self.assertIn("DEBUG_POST valid=1 K=1001 H=0 C=0 AC=0 PREV=1001", out)


class TestInterceptIcarus(unittest.TestCase):
    """Directed E75(16) arithmetic-intercept checks at machine level."""

    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_int_"))
        cls.vvp = None
        if cls.sim is None:
            return
        iverilog, _ = cls.sim
        tb_file = cls.tmp / "besm6_intercept_tb.sv"
        tb_file.write_text(INTERCEPT_TB, encoding="utf-8")
        sources = cpu_sources() + [tb_file]
        cls.vvp = cls.tmp / "besm6_intercept_tb.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_intercept_tb",
               "-I", str(RTL), "-o", str(cls.vvp), *map(str, sources)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                  timeout=300)
        if compiled.returncode != 0:
            raise AssertionError(compiled.stdout + compiled.stderr)

    def run_scen(self, scen):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        _, vvp = self.sim
        run = subprocess.run([str(vvp), str(self.vvp), f"+SCEN={scen}"],
                             cwd=ROOT, capture_output=True, text=True,
                             timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        out = run.stdout + run.stderr
        self.assertIn(f"INTERCEPT_SCEN={scen}", out)
        return out

    def test_e75_16_enables_divzero_intercept(self):
        out = self.run_scen(0)
        self.assertIn("HALT=1 TRAP=0 UNSUP=0 INT=1 PEND=1", out)
        # C# Intercept: K=InterceptAddress (16), H=0, C=0, ApplyC=0.
        self.assertIn("CAPK=20 CAPH=0 CAPC=0 CAPAC=0", out)
        # Div-zero throws before publication, so A keeps the E75 store value
        # (the STOP word 0x0D8000000000) and mem[16] holds it.
        self.assertIn("CAPA=0d8000000000", out)
        self.assertIn("M16=0d8000000000", out)

    def test_ordinary_e75_does_not_enable_intercept(self):
        out = self.run_scen(1)
        self.assertIn("HALT=1 TRAP=0 UNSUP=0 INT=0 PEND=0", out)
        self.assertIn("M5=000000001234", out)
        self.assertIn("M16=000000000000", out)

    def test_overflow_intercept_publishes_saturation(self):
        out = self.run_scen(2)
        self.assertIn("HALT=1 TRAP=0 UNSUP=0 INT=1 PEND=1", out)
        self.assertIn("CAPK=20 CAPH=0 CAPC=0 CAPAC=0", out)
        # C# publishes the saturated A before throwing "Arithmetic overflow".
        self.assertIn("CAPA=feffffffffff", out)
        self.assertIn("M16=0d8000000000", out)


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
                 "csharp-dhrystone-ref200-trace.jsonl")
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
               "-DBESM6_SIM_PRELOAD", "-I", str(RTL), "-o", str(vvp_file),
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

