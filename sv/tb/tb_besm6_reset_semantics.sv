// Verify asynchronous rst and synchronous clear on representative CPU state.
`timescale 1ns/1ps
module tb_besm6_reset_semantics;
  logic clk = 0, rst = 1, clear = 0, req = 0;
  logic [1:0] stage;
  logic [399:0] slots;
  always #5 clk = ~clk;

  besm6_memory_if mem (
    .clk(clk), .rst(rst), .clear_i(clear), .req_i(req), .write_i(1'b1),
    .addr_i(15'd1), .wdata_i(48'h123456789abc), .ext_ready_i(1'b1),
    .ext_rdata_i(48'd0), .ready_o(), .rdata_o(), .store_word_o(),
    .store_buffer_flat_o(slots)
  );
  besm6_control ctl (
    .clk(clk), .rst(rst), .clear_i(clear), .phase_fetch_i(1'b1),
    .fetch_valid_i(1'b1), .mem_ready_i(1'b0), .mem_write_i(1'b0),
    .op_done_i(1'b1), .fault_i(1'b0), .completion_held_i(1'b0),
    .ext_busy_i(1'b0), .dbg_abort_i(1'b0), .valid_i(1'b1),
    .queued_i(1'b1), .halted_i(1'b0), .stage_o(stage), .rpk_o(),
    .pvr_o(), .spop_o(), .izop_o(), .retire_o(), .hold_o(), .retired_o()
  );
  task automatic check(input logic condition, input string label);
    if (condition !== 1'b1) begin
      $display("RESET_SEMANTICS FAIL %s", label);
      $fatal(1);
    end
  endtask
  initial begin
    @(negedge clk); rst = 0;
    @(negedge clk); req = 1;
    @(posedge clk); #1;
    check(slots[50 +: 50] == {2'b00, 48'h123456789abc}, "store before clear");
    check(stage == 2'd1, "stage before clear");
    @(negedge clk); req = 0; clear = 1;
    #1;
    check(slots[50 +: 50] != 0 && stage == 2'd1, "clear is synchronous");
    @(posedge clk); #1;
    check(slots[50 +: 50] == 0 && stage == 0, "clear at clock edge");
    @(negedge clk); clear = 0; req = 1;
    @(posedge clk); #1;
    check(slots[50 +: 50] != 0 && stage == 2'd1, "state restored");
    @(negedge clk); req = 0; rst = 1;
    #1;
    check(slots[50 +: 50] == 0 && stage == 0, "reset is asynchronous");
    $display("RESET_SEMANTICS PASS");
    $finish;
  end
endmodule
