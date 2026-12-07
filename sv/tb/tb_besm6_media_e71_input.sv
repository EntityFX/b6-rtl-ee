// Directed E71 flags==6 terminal-input test for the RTL media block.
//
// It drives the same byte handshake the hybrid DPI queue uses:
//   e71_in_valid/e71_in_data -> guest KOI-7 + NUL in memory.
//
// Phases:
//   1. a queued line "WA\0" is consumed and written to guest memory;
//   2. an empty queue leaves the service busy but non-blocking (simulation
//      keeps advancing); a later NUL completes the empty line;
//   3. a second queued line proves the accumulator is reusable.
//
// This is a service-level directed test, not a CPU OS boot.
`ifndef TB_BESM6_MEDIA_E71_INPUT_SV
`define TB_BESM6_MEDIA_E71_INPUT_SV

module tb_besm6_media_e71_input;
  localparam logic [6:0] OP_E71 = 7'd57;

  logic clk = 1'b0;
  always #5 clk = ~clk;
  logic rst = 1'b1;

  logic clear_i = 1'b0;
  logic start_i = 1'b0;
  logic [6:0] opcode_i = 7'd0;
  logic [14:0] ea_i = 15'd0;
  logic [47:0] a_i = 48'd0;
  logic [5:0] r_i = 6'd0;
  logic [14:0] m14_i = 15'd0;

  logic busy_o, done_o, trap_o, unsupported_o;
  logic [47:0] a_o;
  logic [7:0] char_o;
  logic char_we_o;
  logic e71_in_ready;
  logic [7:0] e71_in_data = 8'd0;
  logic e71_in_valid = 1'b0;

  logic mem_req_o, mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic [47:0] mem_rdata_i;

  logic [47:0] mem [0:32767];
  logic [7:0] chars [0:15];
  integer nchars = 0;
  integer guard = 0;
  integer errors = 0;

  assign mem_rdata_i = mem[mem_addr_o];
  always_ff @(posedge clk) begin
    if (!rst && char_we_o) begin
      if (nchars < 16) chars[nchars] <= char_o;
      nchars <= nchars + 1;
    end
    if (!rst && mem_req_o && mem_write_o)
      mem[mem_addr_o] <= mem_wdata_o;
  end

  besm6_media #(
    .E71_INPUT_ENABLE(1'b1)
  ) dut (
    .clk(clk), .rst(rst), .clear_i(clear_i), .start_i(start_i),
    .opcode_i(opcode_i), .ea_i(ea_i), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .m_flat_i(225'd0), .busy_o(busy_o), .done_o(done_o), .a_o(a_o),
    .trap_o(trap_o), .unsupported_o(unsupported_o),
    .char_o(char_o), .char_we_o(char_we_o),
    .e71_in_valid(e71_in_valid), .e71_in_data(e71_in_data),
    .e71_in_ready(e71_in_ready),
    .mem_req_o(mem_req_o), .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o), .mem_wdata_o(mem_wdata_o),
    .mem_rdata_i(mem_rdata_i), .mem_ready_i(1'b1),
    .media_config_we_i(1'b0), .media_unit_i(6'd24),
    .media_tape_id_i(48'd0), .media_present_i(1'b0),
    .media_writable_i(1'b0)
  );

  task automatic reset_dut;
    begin
      rst = 1'b1;
      start_i = 1'b0;
      e71_in_valid = 1'b0;
      e71_in_data = 8'd0;
      repeat (4) @(negedge clk);
      rst = 1'b0;
      repeat (2) @(negedge clk);
    end
  endtask

  task automatic start_e71(input [14:0] ea);
    begin
      @(negedge clk);
      opcode_i = OP_E71;
      ea_i = ea;
      start_i = 1'b1;
    end
  endtask

  task automatic send_byte(input [7:0] data);
    begin
      @(negedge clk);
      e71_in_valid = 1'b1;
      e71_in_data = data;
      guard = 0;
      while (!e71_in_ready && guard < 2000) begin
        @(negedge clk);
        guard = guard + 1;
      end
      if (!e71_in_ready) begin
        $display("FAIL input ready timeout data=%02h", data);
        errors = errors + 1;
      end
      @(negedge clk);
      e71_in_valid = 1'b0;
      e71_in_data = 8'd0;
    end
  endtask

  task automatic wait_done(input integer limit);
    begin
      guard = 0;
      while (!done_o && !trap_o && !unsupported_o && guard < limit) begin
        @(negedge clk);
        guard = guard + 1;
      end
      if (!done_o || trap_o || unsupported_o) begin
        $display("FAIL E71 input done=%0d trap=%0d unsup=%0d guard=%0d",
                 done_o, trap_o, unsupported_o, guard);
        errors = errors + 1;
      end
      @(negedge clk);
      start_i = 1'b0;
    end
  endtask

  task automatic check_word(input [14:0] addr, input [47:0] want,
                            input [127:0] label);
    begin
      if (mem[addr] !== want) begin
        $display("FAIL %0s addr=%0o got=%012h want=%012h",
                 label, addr, mem[addr], want);
        errors = errors + 1;
      end
    end
  endtask

  initial begin
    for (integer i = 0; i < 32768; i = i + 1) mem[i] = 48'd0;

    // Line "WA\0": flags=6, start_reg=0, start=50, end_reg=0, end=60.
    mem[40] = (48'd6 << 39) | (48'd50 << 24) | 48'd60;
    reset_dut();
    start_e71(15'd40);
    send_byte(8'h57);  // 'W'
    send_byte(8'h41);  // 'A'
    send_byte(8'h00);  // NUL terminator
    wait_done(5000);
    check_word(15'd50, 48'h574100000000, "line WA");
    if (nchars !== 2 || chars[0] !== 8'h2D || chars[1] !== 8'h0D) begin
      $display("FAIL prompt nchars=%0d c0=%02h c1=%02h",
               nchars, chars[0], chars[1]);
      errors = errors + 1;
    end
    $display("E71_INPUT_LINE nchars=%0d word=%012h", nchars, mem[50]);

    // Empty queue: service must stay busy without blocking simulation, then
    // a NUL completes the empty line (one zero word at start).
    reset_dut();
    mem[50] = 48'hFFFFFFFFFFFF;
    start_e71(15'd40);
    repeat (100) @(negedge clk);
    if (!busy_o || done_o) begin
      $display("FAIL empty queue busy=%0d done=%0d", busy_o, done_o);
      errors = errors + 1;
    end
    send_byte(8'h00);
    wait_done(5000);
    check_word(15'd50, 48'h000000000000, "empty line");
    $display("E71_INPUT_EMPTY nonblocking=1 word=%012h", mem[50]);

    // Second line reuses the accumulator: "Q\0".
    reset_dut();
    mem[50] = 48'h0;
    start_e71(15'd40);
    send_byte(8'h51);  // 'Q'
    send_byte(8'h00);
    wait_done(5000);
    check_word(15'd50, 48'h510000000000, "line Q");
    $display("E71_INPUT_SECOND word=%012h", mem[50]);

    if (errors != 0)
      $fatal(1, "E71_INPUT_TB FAIL errors=%0d", errors);
    $display("E71_INPUT_TB PASS");
    $finish;
  end
endmodule

`endif  // TB_BESM6_MEDIA_E71_INPUT_SV
