// Minimal RTL machine harness for a .dub word image.
// It drives the CPU with a single-cycle 32K x 48 RAM and reports the
// architectural state at STOP.  It does not model disk/drum/printer yet.
`ifndef BESM6_TB_SV
`define BESM6_TB_SV

module besm6_tb;
  logic clk = 1'b0;
  logic rst = 1'b1;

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
  logic [49:0] store_word;
  logic [399:0] store_buffer_flat;

  logic        extracode_req;
  logic        extracode_done;
  logic [47:0] extracode_result;
  logic        ext_vector;
  integer      boot_k_arg;
  integer      max_cycles_arg;
  integer      vector_arg;

  logic [14:0] fetch_addr;
  logic [6:0]  opcode;
  logic [1:0]  stage;
  logic        rpk, pvr, spop, izop, retire, hold;
  logic        valid, unsupported, trap, halted;
  logic [63:0] retired;

  logic [47:0] a, y;
  logic [5:0]  r;
  logic [14:0] k, c, ea, effective_addr;
  logic        h, c_active;
  logic [224:0] m_flat;
  logic [14:0] m [1:15];
  genvar gm;

  integer cycles;

  for (gm = 1; gm <= 15; gm++) begin : gen_tb_m
    assign m[gm] = m_flat[(gm-1)*15 +: 15];
  end

  always #5 clk = ~clk;

  besm6_core dut (
    .clk(clk),
    .rst(rst),
    .boot_load_i(boot_load),
    .boot_k_i(boot_k),
    .boot_h_i(boot_h),
    .clear_i(clear),
    .privileged_i(privileged),
    .phase_fetch_i(phase_fetch),
    .fetch_valid_i(fetch_valid),
    .fetch_data_i(fetch_data),
    .fault_i(fault),
    .completion_held_i(completion_held),
    .ext_mem_ready_i(mem_ready),
    .ext_mem_rdata_i(mem_rdata),
    .mem_req_o(mem_req),
    .mem_write_o(mem_write),
    .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata),
    .store_word_o(store_word),
    .store_buffer_flat_o(store_buffer_flat),
    .ext_vector_i(ext_vector),
    .extracode_req_o(extracode_req),
    .extracode_done_i(extracode_done),
    .extracode_result_i(extracode_result),
    .fetch_addr_o(fetch_addr),
    .opcode_o(opcode),
    .stage_o(stage),
    .rpk_o(rpk),
    .pvr_o(pvr),
    .spop_o(spop),
    .izop_o(izop),
    .retire_o(retire),
    .hold_o(hold),
    .valid_o(valid),
    .unsupported_o(unsupported),
    .trap_o(trap),
    .halted_o(halted),
    .retired_o(retired),
    .a_o(a),
    .y_o(y),
    .r_o(r),
    .k_o(k),
    .h_o(h),
    .c_o(c),
    .c_active_o(c_active),
    .ea_o(ea),
    .effective_addr_o(effective_addr),
    .m_flat_o(m_flat)
  );

  besm6_ram ram (
    .clk(clk),
    .rst(rst),
    .req_i(mem_req),
    .write_i(mem_write),
    .addr_i(mem_addr),
    .wdata_i(mem_wdata),
    .fetch_addr_i(fetch_addr),
    .ready_o(mem_ready),
    .rdata_o(mem_rdata),
    .fetch_data_o(fetch_data)
  );

  initial begin
    if (!$value$plusargs("BOOT_K=%d", boot_k_arg)) boot_k_arg = 512;
    if (!$value$plusargs("MAX_CYCLES=%d", max_cycles_arg)) max_cycles_arg = 2000;
    if (!$value$plusargs("VECTOR=%d", vector_arg)) vector_arg = 0;
    boot_load = 1'b0;
    boot_k = boot_k_arg[14:0];
    boot_h = 1'b0;
    ext_vector = (vector_arg != 0);
    clear = 1'b0;
    privileged = 1'b0;
    phase_fetch = 1'b1;
    fetch_valid = 1'b0;
    fault = 1'b0;
    completion_held = 1'b0;
    extracode_done = 1'b0;
    extracode_result = 48'd0;
    cycles = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load = 1'b1;
    @(posedge clk);
    boot_load = 1'b0;
    fetch_valid = 1'b1;
    $display("TB_MEM512=%h MEM513=%h", ram.mem[512], ram.mem[513]);

    // *64 and ij stop at the explicit extracode boundary; acknowledge one
    // cycle so the harness can advance to STOP.
    forever begin
      @(posedge clk);
      cycles = cycles + 1;
      if (!ext_vector && extracode_req) begin
        extracode_done <= 1'b1;
      end else begin
        extracode_done <= 1'b0;
      end
      if (trap || unsupported) begin
        $display("RTL_BLOCK cycles=%0d retired=%0d K=%0o H=%0d opcode=%0o trap=%0d unsupported=%0d M14=%0o",
                 cycles, retired, k, h, opcode, trap, unsupported, m[14]);
        $finish;
      end
      if (halted) begin
        $display("RTL_HALT cycles=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o M15=%0o",
                 cycles, retired, k, h, a, y, r, c, m[14], m[15]);
        $display("RTL_MEM0=%h MEM1=%h MEM512=%h MEM513=%h",
                 ram.mem[0], ram.mem[1], ram.mem[512], ram.mem[513]);
        $finish;
      end
      if (cycles > max_cycles_arg) begin
        $display("RTL_TIMEOUT cycles=%0d retired=%0d stage=%0d K=%0o H=%0d opcode=%0o trap=%0d unsupported=%0d vector=%0d M14=%0o",
                 cycles, retired, stage, k, h, opcode, trap, unsupported, ext_vector, m[14]);
        $finish;
      end
    end
  end
endmodule

`endif  // BESM6_TB_SV
