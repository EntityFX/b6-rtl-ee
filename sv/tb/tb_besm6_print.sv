// Standalone Icarus testbench for the besm6_print *64 service.
//
// The expected byte streams were generated with harness/dubna.py (E64 adapter)
// and are additionally exercised by tests/test_besm6_print_tb.py.  char_o
// carries the GOST code; 0xFE marks end-of-line, 0xFD marks a form feed.
//
// The line-buffer vectors at the end mirror HostedPrintService.Print.cs:
// E64PutChar/E64EmitLine/E64FlushLine/E64Finish (the dirty-line emit before a
// lower-position write, overprint backslash, CR/NEWLINE double flush,
// EOLN/REPEAT non-overwrite, finish flush and the finish skip count).  They run
// with finish_i = 0 across a sequence of *64 calls and pulse finish_i = 1 on
// the last one, which is the C# machine lifecycle (E64Full per call, E64Finish
// at machine stop).  The finish_now_i/finished_o cases model a machine stop
// that arrives OUTSIDE a *64 call: the pending line is flushed by the pulse
// alone, with no dummy call and no extra record marker between calls.
`ifndef TB_BESM6_PRINT_SV
`define TB_BESM6_PRINT_SV

module tb_besm6_print;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        start, clear, fin_en, fin_now;
  logic [6:0]  opcode;
  logic [14:0] ea, m14_i;
  logic [47:0] a_i;
  logic [5:0]  r_i;
  logic [224:0] m_flat;
  logic        busy, done, finished, a_we, y_we, r_we, m14_we, halt, trap, unsup;
  logic [47:0] a_o, y_o;
  logic [14:0] m14_o;
  logic [7:0]  char_o;
  logic        char_we;
  logic        mem_req, mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata;
  logic        mem_ready;

  logic [47:0] mem [0:1023];
  assign mem_ready = mem_req;
  assign mem_rdata = mem[mem_addr[9:0]];

  besm6_print dut (
    .clk(clk), .rst(rst), .clear_i(clear), .start_i(start), .finish_i(fin_en),
    .finish_now_i(fin_now),
    .opcode_i(opcode), .ea_i(ea), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .m_flat_i(m_flat),
    .busy_o(busy), .done_o(done), .finished_o(finished), .a_o(a_o), .a_we_o(a_we),
    .y_o(y_o), .y_we_o(y_we), .r_o(), .r_we_o(r_we),
    .m14_o(m14_o), .m14_we_o(m14_we), .halt_o(halt),
    .trap_o(trap), .unsupported_o(unsup),
    .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready)
  );

  logic [7:0] out [0:511];
  integer     out_len;
  integer     errors = 0;
  integer     checks = 0;
  logic [191:0] old_power;
  integer power_k, power_j;
  logic       cap_unsup, cap_done, cap_trap, cap_fin;

  function automatic logic [47:0] ptr_w(input int start_a, input int end_a,
                                        input int flags, input int sreg,
                                        input int ereg);
    ptr_w = ((sreg & 15) << 44) | ((start_a & 32767) << 24) |
            ((ereg & 15) << 20) | (end_a & 32767) | ((flags & 31) << 39);
  endfunction

  function automatic logic [47:0] info_w(input int fmt, input int digits,
                                         input int width, input int rep,
                                         input int fin, input int off,
                                         input int skip);
    info_w = ((fmt & 15) << 44) | ((off & 127) << 36) |
             ((digits & 127) << 24) | ((fin & 1) << 23) |
             ((skip & 7) << 20) | ((width & 127) << 12) | (rep & 127);
  endfunction

  task automatic clear_mem();
    for (int i = 0; i < 1024; i = i + 1)
      mem[i] = 48'd0;
  endtask

  task automatic reset_out();
    for (int k = 0; k < 512; k = k + 1)
      out[k] = 8'h00;
    out_len = 0;
  endtask

  task automatic print_hex(input string label);
    $write("OUT %s %0d ", label, out_len);
    for (int i = 0; i < out_len; i = i + 1)
      $write("%02x", out[i]);
    $write("\n");
  endtask

  task automatic check_stream(input string label, input int n,
                              input logic [511:0] hex);
    integer d;
    logic [7:0] exp;
    checks = checks + 1;
    if (out_len != n) begin
      errors = errors + 1;
      $display("FAIL %s len=%0d exp=%0d", label, out_len, n);
    end
    d = 0;
    for (int i = 0; i < n; i = i + 1) begin
      exp = (hex >> (8 * (n - 1 - i))) & 8'hFF;
      if (i >= out_len || out[i] !== exp) d = d + 1;
    end
    checks = checks + 1;
    if (d != 0) begin
      errors = errors + 1;
      $display("FAIL %s bytes differ=%0d", label, d);
      print_hex(label);
    end
  endtask

  task automatic check_byte(input int idx, input [7:0] exp, input string label);
    checks = checks + 1;
    if (idx >= out_len || out[idx] !== exp) begin
      errors = errors + 1;
      $display("FAIL %s idx=%0d got=%02h exp=%02h len=%0d",
               label, idx, (idx < out_len) ? out[idx] : 8'hxx, exp, out_len);
    end
  endtask

  // One *64 call.  The ring buffer is not reset here: sequences accumulate.
  task automatic do_call(input [14:0] base, input logic fin);
    integer guard;
    logic found;
    opcode = 7'd52; ea = base; m14_i = base; a_i = 48'd0; r_i = 6'd0;
    fin_en = fin;
    @(negedge clk);
    start = 1'b1;
    @(posedge clk);
    #1;
    start = 1'b0;
    found = 1'b0;
    cap_unsup = 1'b0; cap_done = 1'b0; cap_trap = 1'b0;
    for (guard = 0; guard < 4000 && !found; guard = guard + 1) begin
      @(posedge clk);
      #1;
      if (char_we) begin
        if (out_len < 512)
          out[out_len] = char_o;
        out_len = out_len + 1;
      end
      if (done || unsup || trap) begin
        cap_done  = done;
        cap_unsup = unsup;
        cap_trap  = trap;
        found = 1'b1;
      end
    end
    if (!found) begin
      $display("FAIL print timeout");
      errors = errors + 1;
    end
  endtask

  // Machine-stop E64Finish without a *64 call: pulse finish_now_i while the
  // service is idle, capture the flush bytes and require finished_o.  The
  // ring buffer is not reset: the flush bytes append after the call bytes.
  task automatic do_finish();
    integer guard;
    logic found;
    fin_now = 1'b1;
    @(posedge clk);
    #1;
    fin_now = 1'b0;
    cap_fin = 1'b0;
    cap_done = 1'b0;
    found = 1'b0;
    for (guard = 0; guard < 4000 && !found; guard = guard + 1) begin
      @(posedge clk);
      #1;
      if (char_we) begin
        if (out_len < 512)
          out[out_len] = char_o;
        out_len = out_len + 1;
      end
      if (finished) cap_fin = 1'b1;
      if (done || finished) begin
        cap_done = done;
        found = 1'b1;
      end
    end
    if (!found) begin
      $display("FAIL print finish_now timeout");
      errors = errors + 1;
    end
    checks = checks + 1;
    if (cap_fin !== 1'b1) begin
      errors = errors + 1;
      $display("FAIL finish_now finished_o not pulsed");
    end
  endtask

  // Clear, reset the capture and run one self-contained (finished) call.
  task automatic run64(input [14:0] base);
    reset_out();
    @(negedge clk);
    clear = 1'b1;
    @(posedge clk);
    #1;
    clear = 1'b0;
    do_call(base, 1'b1);
  endtask

  // Start a C#-style sequence: fresh machine line state, no finish per call.
  task automatic run_seq_begin();
    reset_out();
    @(negedge clk);
    clear = 1'b1;
    @(posedge clk);
    #1;
    clear = 1'b0;
  endtask

  task automatic run_real(input string label, input [47:0] val);
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(3, 10, 0, 0, 1, 0, 0);
    mem[13] = val;
    run64(15'd10);
    print_hex(label);
  endtask

  initial begin
    for (power_k = -2; power_k <= 200; power_k = power_k + 1) begin
      old_power = 192'd1;
      for (power_j = 0; power_j < power_k; power_j = power_j + 1)
        old_power = old_power * 192'd10;
      checks = checks + 1;
      if (dut.pow10_192(power_k) !== old_power) begin
        errors = errors + 1;
        $display("FAIL print_pow10 k=%0d", power_k);
      end
    end
    clear_mem();
    start = 1'b0; clear = 1'b0; opcode = 7'd52; ea = 15'd0; m14_i = 15'd0;
    a_i = 48'd0; r_i = 6'd0; fin_en = 1'b1; fin_now = 1'b0; m_flat = 225'd0;
    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(posedge clk);

    // 1. GOST "HI"
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2D427A000000;
    run64(15'd10);
    print_hex("gost_hi");
    check_byte(0, 8'h2D, "gost_hi[0]");
    check_byte(1, 8'h42, "gost_hi[1]");
    check_byte(2, 8'hFE, "gost_hi[2]");
    checks = checks + 1;
    if (out_len != 3) begin errors = errors + 1; $display("FAIL gost_hi len"); end

    // 2. GOST two lines "A(0x20) B(0x21) NL C(0x22) D(0x23) EOF"
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20218C2223FF;
    run64(15'd10);
    print_hex("gost_two");

    // 3. Octal, 16 digits
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(2, 16, 0, 0, 1, 0, 0);
    mem[13] = 48'h123456789ABC;
    run64(15'd10);
    print_hex("octal");
    check_byte(0, 8'h00, "octal[0]");
    check_byte(15, 8'h04, "octal[15]");
    check_byte(16, 8'hFE, "octal[16]");
    checks = checks + 1;
    if (out_len != 17) begin errors = errors + 1; $display("FAIL octal len"); end

    // 4. Hex, 12 digits
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(6, 12, 0, 0, 1, 0, 0);
    mem[13] = 48'h123456789ABC;
    run64(15'd10);
    print_hex("hex");

    // 5. Instruction format
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(1, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h001010100000;
    run64(15'd10);
    print_hex("instr");

    // 6. ITM digits 0 1 2
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(4, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h000102600000;
    run64(15'd10);
    print_hex("itm");

    // 7. Dubna raw mode (flags & 010)
    clear_mem();
    mem[10] = ptr_w(13, 13, 8, 0, 0);
    mem[13] = 48'h2D427E0F0F0F;
    run64(15'd10);
    print_hex("dubna");

    // A raw Dubna pointer uses its index register just like regular E64.
    clear_mem();
    mem[10] = ptr_w(13, 14, 8, 1, 1);
    mem[13] = 48'h22237E000000;
    mem[113] = 48'h2D427E000000;
    m_flat[0 +: 15] = 15'd100;
    run64(15'd10);
    print_hex("dubna_indexed");
    check_byte(0, 8'h2D, "dubna_indexed[0]");
    check_byte(1, 8'h42, "dubna_indexed[1]");
    m_flat = 225'd0;

    // BytePointer.Get consumes a GOST terminator in byte 0, so the returned
    // word address advances and the finished line must be emitted.
    clear_mem();
    mem[10] = ptr_w(13, 14, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h202122232425;
    mem[14] = 48'h990000000000;
    run64(15'd10);
    print_hex("gost_end_byte0");
    check_stream("gost_end_byte0", 7, 64'h202122232425fe);

    // 8. Octal, two words (repeat=1)
    clear_mem();
    mem[10] = ptr_w(13, 14, 0, 0, 0);
    mem[11] = info_w(2, 16, 0, 1, 1, 0, 0);
    mem[13] = 48'h123456789ABC;
    mem[14] = 48'h0000000000FF;
    run64(15'd10);
    print_hex("octal2");

    // 9. Real format (3/11), digits=10.
    run_real("real_zero", 48'h000000000000);
    run_real("real_1p5", 48'h82c000000000);
    run_real("real_m2p5", 48'h856000000000);
    run_real("real_12345", 48'h9cc0e6b645a2);
    run_real("real_1e6", 48'ha8f424000000);
    run_real("real_0p001", 48'h6e83126e978d);
    run_real("real_2p414", 48'h849a827999fd);
    check_byte(0, 8'h0F, "real_2p414[0]");
    check_byte(1, 8'h0A, "real_2p414[1]");
    check_byte(2, 8'h02, "real_2p414[2]");
    check_byte(7, 8'h01, "real_2p414[7]");
    check_byte(8, 8'h10, "real_2p414[8]");
    check_byte(12, 8'hFE, "real_2p414[12]");
    checks = checks + 1;
    if (out_len != 13) begin errors = errors + 1; $display("FAIL real_2p414 len"); end

    // 10. Index register form: M[start_reg] is added to start_addr, and a
    // resulting zero start address is refused (C#: "bad start_addr").
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 1, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2D427A000000;
    reset_out();
    @(negedge clk);
    clear = 1'b1;
    @(posedge clk);
    #1;
    clear = 1'b0;
    m_flat = 225'd0;                        // M1 = 0 -> address 13 is valid
    do_call(15'd10, 1'b1);
    print_hex("indexed_zero");
    check_byte(0, 8'h2D, "indexed_zero[0]");
    check_byte(1, 8'h42, "indexed_zero[1]");
    check_byte(2, 8'hFE, "indexed_zero[2]");
    checks = checks + 1;
    if (out_len != 3) begin errors = errors + 1; $display("FAIL indexed_zero len"); end

    reset_out();
    @(negedge clk);
    clear = 1'b1;
    @(posedge clk);
    #1;
    clear = 1'b0;
    m_flat = 225'd0;
    m_flat[0 +: 15] = 15'h7FF3;             // 13 + 0x7FF3 wraps to 0
    do_call(15'd10, 1'b1);
    checks = checks + 1;
    if (cap_unsup !== 1'b1) begin
      errors = errors + 1;
      $display("FAIL zero start address should be unsupported");
    end
    m_flat = 225'd0;

    // 11. Real hello.dub control list (base 0o1002 = 514).
    clear_mem();
    mem[514] = 48'h000204000000; // start 516, end 0
    mem[515] = 48'h000000800000; // GOST, finish
    mem[516] = 48'h2D427A000000; // 'H' 'I' END
    run64(15'd514);
    print_hex("hello_dub");
    check_byte(0, 8'h2D, "hello_dub[0]");
    check_byte(1, 8'h42, "hello_dub[1]");
    check_byte(2, 8'hFE, "hello_dub[2]");
    checks = checks + 1;
    if (out_len != 3) begin errors = errors + 1; $display("FAIL hello_dub len"); end

    // 12. Two independent finished calls do not leak a separator: each call
    // starts with skip_lines = 0 and ends with one 0xFE.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20217A000000;             // A B END
    run64(15'd10);
    mem[13] = 48'h22237A000000;             // C D END
    do_call(15'd10, 1'b1);
    print_hex("finish_reset");
    check_stream("finish_reset", 6, 64'h2021fe2223fe);

    // 13. Dirty line emitted before a lower-position write; the last call
    // (finish_i = 1) flushes the pending line.  C#: call 1 marks "AB" dirty,
    // call 2 emits it at the saved position 0 and writes "CD", the finish
    // emits "CD" + record marker.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20217A000000;             // A B END
    run_seq_begin();
    do_call(15'd10, 1'b0);
    mem[13] = 48'h22237A000000;             // C D END
    do_call(15'd10, 1'b0);
    mem[13] = 48'h7A0000000000;             // END only
    do_call(15'd10, 1'b1);
    print_hex("dirty_emit");
    check_stream("dirty_emit", 6, 64'h2021fe2223fe);

    // 14. Overprint on an occupied cell: "ABC", SET_POS 0, OVERPRINT (space
    // advances to cell 1), then 'C' over cell 'B' -> E64FlushLine + "\", and
    // the finish flushes the resulting " C" line.
    clear_mem();
    mem[10] = ptr_w(13, 14, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2021227B008A;             // A B C pos=0 OVERPR
    mem[14] = 48'h227A00000000;             // C END
    run64(15'd10);
    print_hex("overprint");
    check_stream("overprint", 8, 64'h2021225cfe0f22fe);

    // 15. CR/NEWLINE with a pending dirty line emits twice: text, record
    // marker, then the extra record of the second E64EmitLine.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20217A000000;             // A B END
    run_seq_begin();
    do_call(15'd10, 1'b0);
    mem[13] = 48'h8C227A000000;             // NEWLINE C END
    do_call(15'd10, 1'b0);
    mem[13] = 48'h7A0000000000;
    do_call(15'd10, 1'b1);
    print_hex("cr_double");
    check_stream("cr_double", 6, 64'h2021fefe22fe);

    // 16. EOLN over occupied cells only advances the cursor: "ABC", pos=1,
    // EOLN 3 with lastCh='C' -> "ABCC" (not "ACCC").
    clear_mem();
    mem[10] = ptr_w(13, 14, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2021227B017C;             // A B C pos=1 EOLN
    mem[14] = 48'h037A00000000;             // count 3, END
    run64(15'd10);
    print_hex("eoln_keep");
    check_stream("eoln_keep", 5, 64'h20212222fe);

    // 17. REPEAT has the same non-overwrite rule.
    clear_mem();
    mem[10] = ptr_w(13, 14, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2021227B01B5;             // A B C pos=1 REPEAT
    mem[14] = 48'h037A00000000;
    run64(15'd10);
    print_hex("repeat_keep");
    check_stream("repeat_keep", 5, 64'h20212222fe);

    // 18. Finish flush: a dirty line with no separator pending is emitted
    // without a leading marker, then gets the trailing record marker.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2D427A000000;             // H I END
    run64(15'd10);
    print_hex("finish_flush");
    check_stream("finish_flush", 3, 64'h2d42fe);

    // 19. The finish skip field is applied after the emit (C# sets
    // _e64SkipLines = skip + 1 after E64EmitLine), so it separates the NEXT
    // physical line by skip blank records.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 2);   // finish, skip = 2
    mem[13] = 48'h20217A000000;             // A B END
    run_seq_begin();
    do_call(15'd10, 1'b0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h22237A000000;             // C D END
    do_call(15'd10, 1'b0);
    mem[13] = 48'h7A0000000000;
    do_call(15'd10, 1'b1);
    print_hex("finish_skip");
    check_stream("finish_skip", 8, 64'h2021fefefe2223fe);

    // 20. NEWPAGE puts its space before _e64SkipLines = -1, so the following
    // NEWLINE flushes the pending text with the form feed in front of it:
    // FD, "A", FE, "B", FE.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20818C227A00;             // A NEWPAGE NEWLINE B END
    run64(15'd10);
    print_hex("newpage_ff");
    check_stream("newpage_ff", 5, 64'hfd20fe22fe);

    // 21. finish_now_i flush of a partial mid-buffer line (single-call
    // finish): a fin=1 *64 call with finish_i=0 only marks "HELLO" (5 of the
    // 128 cells) dirty.  The machine-stop pulse must emit those 5 cells plus
    // the trailing record marker, pulse finished_o, and clear position/
    // skip/line counters.  A second pulse is a no-op (finished_o only), and
    // the next call starts at column 0 with no leading record marker.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h24252627287A;             // 5 text cells + END
    run_seq_begin();
    do_call(15'd10, 1'b0);
    checks = checks + 1;
    if (out_len != 0) begin errors = errors + 1; $display("FAIL mid_buffer pending"); end
    do_finish();
    print_hex("finish_now_mid");
    check_stream("finish_now_mid", 6, 64'h2425262728fe);
    do_finish();
    print_hex("finish_now_again");
    checks = checks + 1;
    if (out_len != 6) begin
      errors = errors + 1;
      $display("FAIL finish_now_again len=%0d exp=6", out_len);
    end
    mem[13] = 48'h2D427A000000;             // H I END
    do_call(15'd10, 1'b1);
    print_hex("finish_now_resume");
    check_stream("finish_now_resume", 9, {64'h2425262728fe, 8'h2d, 8'h42, 8'hfe});

    // 22. Two consecutive deferred calls, one machine-stop flush: call 1 marks
    // "AB" dirty, call 2 emits it (saved position restored) and marks "CD"
    // dirty, the finish_now pulse emits "CD" + the single trailing marker.
    // Exactly one 0xFE between the calls, none doubled.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20217A000000;             // A B END
    run_seq_begin();
    do_call(15'd10, 1'b0);
    checks = checks + 1;
    if (out_len != 0) begin errors = errors + 1; $display("FAIL two_call call1 pending"); end
    mem[13] = 48'h22237A000000;             // C D END
    do_call(15'd10, 1'b0);
    // Call 2 emitted the deferred "AB" cells; its record marker is still owed
    // (skip_lines = 1) until the finish flush.
    checks = checks + 1;
    if (out_len != 2) begin errors = errors + 1; $display("FAIL two_call call2 pending"); end
    do_finish();
    print_hex("finish_now_two");
    check_stream("finish_now_two", 6, 64'h2021fe2223fe);

    // 23. Finish mid-buffer after a separator is already owed: "AB" then
    // NEWLINE inside one deferred call emits "AB" and leaves skip_lines = 1;
    // "CD" stays dirty.  The finish_now pulse must pay the owed record
    // marker BEFORE "CD", then terminate "CD" with its own marker.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h20218C22237A;             // A B NEWLINE C D END
    run_seq_begin();
    do_call(15'd10, 1'b0);
    do_finish();
    print_hex("finish_now_sep");
    check_stream("finish_now_sep", 6, 64'h2021fe2223fe);

    if (errors == 0)
      $display("TB_BESM6_PRINT PASS checks=%0d", checks);
    else
      $display("TB_BESM6_PRINT FAIL errors=%0d checks=%0d", errors, checks);
    $finish;
  end
endmodule

`endif  // TB_BESM6_PRINT_SV
