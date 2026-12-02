// Targeted ISA harness: CPU + single-cycle 32K x 48 RAM.
//
// Loads a hex word image (+MEM), boots at +BOOTK (decimal), runs until
// STOP/trap/unsupported or +MAX (decimal), then prints the architectural state
// and a memory window.  It is a functional CPU test, not an OS boot or
// synthesis/timing proof.
`ifndef BESM6_ISA_TB_SV
`define BESM6_ISA_TB_SV

module besm6_isa_tb;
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
  logic [49:0] store_word;
  logic [399:0] store_buffer_flat;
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
  integer bootk_arg;
  integer boot_max;
  integer membase_arg;
  integer memcount_arg;
  integer i;

  for (gm = 1; gm <= 15; gm++) begin : gen_tb_m
    assign m[gm] = m_flat[(gm-1)*15 +: 15];
  end

  // Optional per-instruction architectural trace (+TRACE).
  always @(posedge clk) begin
    if (!rst && retire && $test$plusargs("TRACE"))
      $display("ISA_TRACE op=%0o K=%0o H=%0d A=%012h Y=%012h R=%02h EA=%0o OPQ=%012h M15=%05o",
               opcode, k, h, a, y, r, effective_addr, dut.operand_q, m[15]);
  end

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
    .ext_done_i(1'b0),
    .ext_a_i(48'd0),
    .ext_a_we_i(1'b0),
    .ext_r_i(6'd0),
    .ext_r_we_i(1'b0),
    .ext_halt_i(1'b0),
    .ext_trap_i(1'b0),
    .ext_vector_i(1'b0),
    .extracode_req_o(),
    .extracode_done_i(1'b0),
    .extracode_result_i(48'd0),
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
    boot_load = 1'b0;
    boot_k = 15'o1000;
    boot_h = 1'b0;
    clear = 1'b0;
    privileged = 1'b0;
    phase_fetch = 1'b1;
    fetch_valid = 1'b0;
    fault = 1'b0;
    completion_held = 1'b0;
    cycles = 0;
    if ($value$plusargs("BOOTK=%d", bootk_arg))
      boot_k = bootk_arg[14:0];
    boot_h = 1'b0;
    if (!$value$plusargs("MAX=%d", boot_max))
      boot_max = 20000;
    if (!$value$plusargs("MEMBASE=%d", membase_arg))
      membase_arg = 15'o1000;
    if (!$value$plusargs("MEMCOUNT=%d", memcount_arg))
      memcount_arg = 32;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load = 1'b1;
    @(posedge clk);
    boot_load = 1'b0;
    fetch_valid = 1'b1;

    while (!halted && !trap && !unsupported && cycles < boot_max) begin
      @(posedge clk);
      cycles = cycles + 1;
    end
    #1;

    $display("ISA_STATE halted=%0d trap=%0d unsupported=%0d cycles=%0d retired=%0d K=%0o H=%0d A=%012h Y=%012h R=%02h C=%0o EA=%0o M14=%0o M15=%0o",
             halted, trap, unsupported, cycles, retired, k, h, a, y, r, c,
             effective_addr, m[14], m[15]);
    for (i = 1; i <= 15; i = i + 1)
      $write("ISA_M%0d=%05o ", i, m[i]);
    $write("\n");
    for (i = 0; i < memcount_arg; i = i + 1)
      $write("ISA_MEM%0o=%012h ", membase_arg + i, ram.mem[membase_arg + i]);
    $write("\n");
    $finish;
  end
endmodule

`endif  // BESM6_ISA_TB_SV
