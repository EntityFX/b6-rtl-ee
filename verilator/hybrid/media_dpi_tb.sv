// Standalone self-test for the hybrid media DPI shim and full C++ model.
//
// Verifies the upload/service/download handshake, E71 terminal bytes, E57
// floor/delay/Forex A results, and unsupported traps.  This is a model smoke
// test, not media signoff; RTL besm6_media on Icarus remains the reference.
`ifndef BESM6_MEDIA_DPI_TB_SV
`define BESM6_MEDIA_DPI_TB_SV

module media_dpi_tb;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic        rst = 1'b1;
  logic        clear_i = 1'b0;
  logic        start_i = 1'b0;
  logic [6:0]  opcode_i = 7'd0;
  logic [14:0] ea_i = 15'd0;
  logic [47:0] a_i = 48'd0;
  logic [5:0]  r_i = 6'd0;
  logic [14:0] m14_i = 15'd0;
  logic [224:0] m_flat_i = 225'd0;

  logic        busy_o, done_o, a_we_o, y_we_o, r_we_o, m14_we_o;
  logic        halt_o, trap_o, unsupported_o, char_we_o;
  logic [47:0] a_o, y_o;
  logic [5:0]  r_o;
  logic [14:0] m14_o;
  logic [7:0]  char_o;

  logic        mem_req_o, mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic        mem_ready_i;
  logic [47:0] mem_rdata_i;

  logic [47:0] mem [0:32767];
  assign mem_ready_i = mem_req_o;
  assign mem_rdata_i = mem[mem_addr_o];

  always_ff @(posedge clk) begin
    if (!rst && mem_req_o && mem_write_o)
      mem[mem_addr_o] <= mem_wdata_o;
  end

  besm6_media_dpi dut (
    .clk(clk), .rst(rst), .clear_i(clear_i),
    .start_i(start_i), .opcode_i(opcode_i), .ea_i(ea_i), .a_i(a_i),
    .r_i(r_i), .m14_i(m14_i), .m_flat_i(m_flat_i),
    .busy_o(busy_o), .done_o(done_o), .a_o(a_o), .a_we_o(a_we_o),
    .y_o(y_o), .y_we_o(y_we_o), .r_o(r_o), .r_we_o(r_we_o),
    .m14_o(m14_o), .m14_we_o(m14_we_o), .halt_o(halt_o),
    .trap_o(trap_o), .unsupported_o(unsupported_o),
    .char_o(char_o), .char_we_o(char_we_o),
    .print_flush_ack_i(1'b1),
    .mem_req_o(mem_req_o), .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o), .mem_wdata_o(mem_wdata_o),
    .mem_rdata_i(mem_rdata_i), .mem_ready_i(mem_ready_i)
  );

  integer errors = 0;
  integer nchars = 0;
  logic [7:0] chars [0:63];

  task automatic check(input bit cond, input string what);
    if (!cond) begin
      errors = errors + 1;
      $display("MEDIA_DPI_TB FAIL %s", what);
    end
  endtask

  task automatic run_service(input int op, input int ea, input logic [47:0] a,
                             input int m12);
    integer guard;
    nchars = 0;
    // Reset per-service state (model images/catalog would persist, but these
    // tests do not use them).
    @(negedge clk); clear_i = 1'b1;
    @(negedge clk); clear_i = 1'b0;
    @(negedge clk);
    opcode_i = 7'(op);
    ea_i     = 15'(ea);
    a_i      = a;
    m_flat_i = 225'd0;
    m_flat_i[165 +: 15] = 15'(m12);
    start_i  = 1'b1;
    @(negedge clk);
    start_i = 1'b0;
    guard = 0;
    while (!done_o && !trap_o && guard < 300000) begin
      @(posedge clk);
      #1;
      if (char_we_o) begin
        chars[nchars] = char_o;
        nchars = nchars + 1;
      end
      guard = guard + 1;
    end
    @(negedge clk);
  endtask

  initial begin
    for (int i = 0; i < 32768; i = i + 1) mem[i] = 48'd0;

    repeat (3) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    // E71 flags == 4, start M12 + 0, read until NUL.  Control word at 0o100,
    // text "ABC\0" at 0o200.
    mem[15'o100] = 48'hC20000000000;
    mem[15'o200] = 48'h414243000000;

    run_service(57, 15'o100, 48'd0, 15'o200);
    check(done_o === 1'b1, "E71 done");
    check(trap_o === 1'b0, "E71 no trap");
    check(unsupported_o === 1'b0, "E71 not unsupported");
    check(a_we_o === 1'b0, "E71 does not write A");
    check(nchars == 4, "E71 char count");
    if (nchars >= 4) begin
      check(chars[0] === 8'h41, "E71 byte A");
      check(chars[1] === 8'h42, "E71 byte B");
      check(chars[2] === 8'h43, "E71 byte C");
      check(chars[3] === 8'h0A, "E71 LF");
    end

    // E71 flags == 0 is a successful no-op.
    mem[15'o101] = 48'd0;
    run_service(57, 15'o101, 48'd0, 15'd0);
    check(done_o === 1'b1, "E71 flags0 done");
    check(trap_o === 1'b0, "E71 flags0 no trap");
    check(nchars == 0, "E71 flags0 no chars");

    // E71 flags == 1 (puncher) is an explicit unsupported trap.
    mem[15'o102] = 48'h008000000000;
    run_service(57, 15'o102, 48'd0, 15'd0);
    check(done_o === 1'b0, "E71 flags1 no done");
    check(trap_o === 1'b1, "E71 flags1 trap");
    check(unsupported_o === 1'b1, "E71 flags1 unsupported");

    // E57 EA=0 floor(A): A write enabled.
    run_service(47, 15'd0, 48'd0, 15'd0);
    check(done_o === 1'b1, "E57 floor done");
    check(trap_o === 1'b0, "E57 floor no trap");
    check(a_we_o === 1'b1, "E57 floor writes A");
    check(a_o === 48'd0, "E57 floor(0) = 0");

    // E57 EA=3 hosted delay: successful no-op, no A write.
    run_service(47, 15'd3, 48'd0, 15'd0);
    check(done_o === 1'b1, "E57 delay done");
    check(a_we_o === 1'b0, "E57 delay no A write");

    // E57 EA=5 Forex: A = 0 with a write.
    run_service(47, 15'd5, 48'h123456789ABC, 15'd0);
    check(done_o === 1'b1, "E57 forex done");
    check(a_we_o === 1'b1, "E57 forex writes A");
    check(a_o === 48'd0, "E57 forex A=0");

    // Unknown media opcode is an explicit unsupported trap.
    run_service(55, 15'd0, 48'd0, 15'd0);
    check(done_o === 1'b0, "unknown opcode no done");
    check(trap_o === 1'b1, "unknown opcode trap");
    check(unsupported_o === 1'b1, "unknown opcode unsupported");

    if (errors == 0) begin
      $display("MEDIA_DPI_TB PASS");
      $finish;
    end else begin
      $fatal(1, "MEDIA_DPI_TB FAIL errors=%0d", errors);
    end
  end
endmodule

`endif  // BESM6_MEDIA_DPI_TB_SV
