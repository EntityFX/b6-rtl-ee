// Exercise the *64 wrapper's machine-stop flush through its public char port.
`timescale 1ns/1ps
module tb_besm6_deferred_print;
  logic clk = 0, rst = 1, req = 0, finish_now = 0;
  logic done, trap, unsup, finished, mem_req, mem_write, char_we;
  logic [14:0] mem_addr;
  logic [7:0] char_data;
  logic [47:0] mem [0:31];
  logic [7:0] chars [0:7];
  integer n = 0, guard;
  always #5 clk = ~clk;
  always @(posedge clk)
    if (!rst && char_we) begin
      if (n < 8) chars[n] = char_data;
      n = n + 1;
    end

  besm6_xc_wrapper dut (
    .clk(clk), .rst(rst), .clear_i(1'b0), .req_i(req), .opcode_i(7'd52),
    .ea_i(15'd10), .m14_i(15'd10), .a_i(48'd0), .r_i(6'd0), .m_flat_i(225'd0),
    .done_o(done), .trap_o(trap), .unsupported_o(unsup),
    .char_o(char_data), .char_we_o(char_we), .print_deferred_i(1'b1),
    .print_finish_now_i(finish_now), .print_finished_o(finished),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_rdata_i(mem[mem_addr[4:0]]), .mem_ready_i(mem_req),
    .media_config_we_i(1'b0), .media_unit_i(6'd24), .media_tape_id_i(48'd0),
    .media_present_i(1'b0), .media_writable_i(1'b0)
  );
  initial begin
    for (integer i = 0; i < 32; i = i + 1) mem[i] = 0;
    mem[10] = (48'd13 << 24) | 48'd13;
    mem[11] = 48'h000000800000;
    mem[13] = 48'h2D427A000000;
    repeat (3) @(negedge clk);
    rst = 0;
    @(negedge clk); req = 1;
    guard = 0;
    while (!done && !trap && !unsup && guard < 4000) begin
      @(negedge clk); guard = guard + 1;
    end
    if (!done || trap || unsup || n != 0) $fatal(1, "deferred call failed n=%0d", n);
    req = 0;
    repeat (3) @(negedge clk);
    finish_now = 1;
    @(negedge clk); finish_now = 0;
    guard = 0;
    while (!finished && guard < 4000) begin
      @(negedge clk); guard = guard + 1;
    end
    if (!finished || n != 3 || chars[0] != 8'h2D || chars[1] != 8'h42 || chars[2] != 8'hFE)
      $fatal(1, "deferred flush failed n=%0d chars=%h %h %h", n, chars[0], chars[1], chars[2]);
    $display("DEFERRED_WRAPPER_PRINT PASS");
    $finish;
  end
endmodule
