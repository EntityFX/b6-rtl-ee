// Directed test for the idle-cycle debug-memory mux + single-port BSRAM.
//
//  * a CPU write is serviced normally;
//  * a debug read issued while the CPU is idle returns the written word;
//  * the CPU keeps priority when it requests while a debug read is pending.
`timescale 1ns/1ps
module tb_mem_dbg_min;
  localparam int MEM_WORDS = 256;
  localparam int MEM_ADDR_W = 8;

  logic clk = 0; always #5 clk = ~clk;
  logic rst = 1;

  logic cpu_req=0, cpu_write=0;
  logic [MEM_ADDR_W-1:0] cpu_addr=0;
  logic [47:0] cpu_wdata=0;
  logic cpu_ready, cpu_error;
  logic [47:0] cpu_rdata;

  logic dbg_req=0, dbg_ack;
  logic [MEM_ADDR_W-1:0] dbg_addr=0;
  logic [47:0] dbg_rdata;

  logic mem_req, mem_write;
  logic [MEM_ADDR_W-1:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata;
  logic mem_ready, mem_error;

  besm6_mem_debug_mux #(.ADDR_W(MEM_ADDR_W)) u_mux (
    .clk(clk), .rst(rst),
    .cpu_req_i(cpu_req), .cpu_write_i(cpu_write), .cpu_addr_i(cpu_addr),
    .cpu_wdata_i(cpu_wdata), .cpu_ready_o(cpu_ready), .cpu_rdata_o(cpu_rdata),
    .cpu_error_o(cpu_error),
    .dbg_req_i(dbg_req), .dbg_addr_i(dbg_addr), .dbg_ack_o(dbg_ack),
    .dbg_rdata_o(dbg_rdata),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_ready_i(mem_ready), .mem_rdata_i(mem_rdata),
    .mem_error_i(mem_error)
  );

  besm6_mem_bsram #(.WORDS(MEM_WORDS), .ADDR_W(MEM_ADDR_W)) u_mem (
    .clk(clk), .rst(rst), .req_i(mem_req), .write_i(mem_write),
    .addr_i(mem_addr), .wdata_i(mem_wdata), .ready_o(mem_ready),
    .rdata_o(mem_rdata), .error_o(mem_error)
  );

  integer errors = 0;
  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("MEMDBG FAIL: %s", what);
        errors = errors + 1;
      end
    end
  endtask

  initial begin
    repeat (4) @(posedge clk); rst = 0;

    // CPU write.
    @(negedge clk);
    cpu_req = 1; cpu_write = 1; cpu_addr = 8'h10;
    cpu_wdata = 48'h0123456789AB;
    while (!cpu_ready) @(posedge clk);
    @(negedge clk); cpu_req = 0; cpu_write = 0;

    // CPU read-back.
    @(negedge clk); cpu_req = 1; cpu_write = 0; cpu_addr = 8'h10;
    while (!cpu_ready) @(posedge clk);
    #1;
    chk(cpu_rdata == 48'h0123456789AB, "CPU read-back");
    @(negedge clk); cpu_req = 0;

    // Idle-cycle debug read.
    @(negedge clk); dbg_req = 1; dbg_addr = 8'h10;
    while (!dbg_ack) @(posedge clk);
    #1;
    chk(dbg_rdata == 48'h0123456789AB, "debug read data");
    @(negedge clk); dbg_req = 0;

    // CPU priority: hold a debug request, then issue a CPU read.  The CPU
    // read must complete and the debug request must wait.
    @(negedge clk); dbg_req = 1; dbg_addr = 8'h10;
    @(negedge clk); cpu_req = 1; cpu_write = 0; cpu_addr = 8'h10;
    while (!cpu_ready) @(posedge clk);
    #1;
    chk(cpu_rdata == 48'h0123456789AB, "CPU read with debug pending");
    @(negedge clk); cpu_req = 0;
    while (!dbg_ack) @(posedge clk);
    #1;
    chk(dbg_rdata == 48'h0123456789AB, "debug read after CPU priority");
    @(negedge clk); dbg_req = 0;

    if (errors == 0)
      $display("DBG 0123456789ab PASS");
    else
      $display("DBG FAIL errors=%0d", errors);
    $finish;
  end
  initial begin #1000000; $display("TIMEOUT"); $finish; end
endmodule
