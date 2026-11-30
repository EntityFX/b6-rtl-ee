// Standalone Icarus testbench for the besm6_print *64 service.
//
// The expected byte streams were generated with harness/dubna.py (E64 adapter)
// and are additionally re-derived by tests/test_besm6_math.py.  char_o carries
// the GOST code; 0xFE marks end-of-line, 0xFD marks a form feed.
`ifndef TB_BESM6_PRINT_SV
`define TB_BESM6_PRINT_SV

module tb_besm6_print;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        start, clear;
  logic [6:0]  opcode;
  logic [14:0] ea, m14_i;
  logic [47:0] a_i;
  logic [5:0]  r_i;
  logic        busy, done, a_we, y_we, r_we, m14_we, halt, trap, unsup;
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
    .clk(clk), .rst(rst), .clear_i(clear), .start_i(start),
    .opcode_i(opcode), .ea_i(ea), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .busy_o(busy), .done_o(done), .a_o(a_o), .a_we_o(a_we),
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
  logic       cap_unsup, cap_done, cap_trap;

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

  task automatic print_hex(input string label);
    $write("OUT %s %0d ", label, out_len);
    for (int i = 0; i < out_len; i = i + 1)
      $write("%02x", out[i]);
    $write("\n");
  endtask

  task automatic check_byte(input int idx, input [7:0] exp, input string label);
    checks = checks + 1;
    if (idx >= out_len || out[idx] !== exp) begin
      errors = errors + 1;
      $display("FAIL %s idx=%0d got=%02h exp=%02h len=%0d",
               label, idx, (idx < out_len) ? out[idx] : 8'hxx, exp, out_len);
    end
  endtask

  task automatic run64(input [14:0] base);
    integer guard;
    logic found;
    for (int k = 0; k < 512; k = k + 1)
      out[k] = 8'h00;
    out_len = 0;
    opcode = 7'd52; ea = base; m14_i = base; a_i = 48'd0; r_i = 6'd0;
    @(negedge clk);
    clear = 1'b1;
    @(posedge clk);
    #1;
    clear = 1'b0;
    @(negedge clk);
    start = 1'b1;
    @(posedge clk);
    #1;
    start = 1'b0;
    found = 1'b0;
    cap_unsup = 1'b0; cap_done = 1'b0; cap_trap = 1'b0;
    for (guard = 0; guard < 2000 && !found; guard = guard + 1) begin
      @(posedge clk);
      #1;
      if (char_we) begin
        if (out_len < 512) begin
          out[out_len] = char_o;
        end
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

  task automatic run_real(input string label, input [47:0] val);
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 0, 0);
    mem[11] = info_w(3, 10, 0, 0, 1, 0, 0);
    mem[13] = val;
    run64(15'd10);
    print_hex(label);
  endtask

  initial begin
    clear_mem();
    start = 1'b0; clear = 1'b0; opcode = 7'd52; ea = 15'd0; m14_i = 15'd0;
    a_i = 48'd0; r_i = 6'd0;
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

    // 10. Non-zero index register is explicitly unsupported.
    clear_mem();
    mem[10] = ptr_w(13, 13, 0, 1, 0);
    mem[11] = info_w(0, 0, 0, 0, 1, 0, 0);
    mem[13] = 48'h2D427A000000;
    run64(15'd10);
    checks = checks + 1;
    if (cap_unsup !== 1'b1) begin
      errors = errors + 1;
      $display("FAIL indexed descriptor should be unsupported");
    end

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

    if (errors == 0)
      $display("TB_BESM6_PRINT PASS checks=%0d", checks);
    else
      $display("TB_BESM6_PRINT FAIL errors=%0d checks=%0d", errors, checks);
    $finish;
  end
endmodule

`endif  // TB_BESM6_PRINT_SV
