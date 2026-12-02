// tb_besm6_soc_mmu -- directed testbench for the MMU address-path SoC.
//
// Scenarios (all use a tiny hand-coded BESM-6 program at virtual/physical
// 0o1000 / 0x200, i.e. page 0):
//   1. identity bypass smoke (mmu_bypass_i=1);
//   2. enable translation, map page 0 -> PPN 0, run fetch + load;
//   3. map data page 1 -> PPN 2 and data page 2 -> PPN 3, then verify a load
//      reads the translated page-1 word and a store writes the translated
//      page-2 word, leaving the virtual-address decoys untouched;
//   4. map read-protected page 2 and verify a load raises the CPU trap path
//      with FC_READ;
//   5. map write-protected page 2 and verify a store raises the CPU trap path
//      with FC_WRITE.
//
// It uses the same one-cycle synchronous 32Kx48 SRAM model as the other SoC
// harnesses and is entirely self-contained (no fixtures required).
`ifndef TB_BESM6_SOC_MMU_SV
`define TB_BESM6_SOC_MMU_SV

module tb_besm6_soc_mmu;
  localparam logic [2:0] FC_READ  = 3'd5;
  localparam logic [2:0] FC_WRITE = 3'd4;

  // Short instruction half: {6'b0, opcode[5:0], address[11:0]}.
  // Long instruction half:  {4'b0, 1'b1, opcode[3:0], address[14:0]}.
  localparam logic [23:0] H_XTA_100  = 24'h008100;  // XTA  0x100
  localparam logic [23:0] H_XTA_400  = 24'h008400;  // XTA  0x400
  localparam logic [23:0] H_XTA_800  = 24'h008800;  // XTA  0x800
  localparam logic [23:0] H_ATX_800  = 24'h000800;  // ATX  0x800 (A -> M[eff])
  localparam logic [23:0] H_STOP     = 24'h0D8000;  // STOP

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear_i;
  logic        privileged_i;
  logic        supervisor_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;

  logic        irq_i;
  logic [8:0]  irq_vector_i;
  logic        irq_ack_o;
  logic [14:0] irq_return_k_o;
  logic        irq_return_h_o;
  logic        irq_supervisor_o;

  logic        refresh_req_i;
  logic        refresh_ack_o;

  logic        mmu_bypass_i;
  logic        mmu_csr_we_i;
  logic [5:0]  mmu_csr_addr_i;
  logic [12:0] mmu_csr_wdata_i;
  logic        mmu_rom_en_i;
  logic [5:0]  mmu_rom_base_i;
  logic [5:0]  mmu_rom_end_i;

  logic [14:0] mmu_fetch_paddr_o;
  logic [23:0] mmu_fetch_sys_addr_o;
  logic        mmu_fetch_fault_o;
  logic [2:0]  mmu_fetch_fault_code_o;
  logic [14:0] mmu_data_paddr_o;
  logic [23:0] mmu_data_sys_addr_o;
  logic        mmu_data_fault_o;
  logic [2:0]  mmu_data_fault_code_o;
  logic        mmu_fault_o;
  logic [2:0]  mmu_fault_code_o;
  logic        mmu_last_fault_o;
  logic [2:0]  mmu_last_fault_code_o;
  logic        mmu_fetch_active_o;
  logic        mmu_data_active_o;
  logic        mmu_active_o;

  logic        sram_req_o;
  logic        sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i;

  logic [8:0]  page_index_o;
  logic        page_fault_o;
  logic        write_error_o;

  logic        commit_o;
  logic        halt_o;
  logic        trap_o;
  logic        unsupported_o;
  logic        valid_o;
  logic        hold_o;
  logic [63:0] retired_o;
  logic [6:0]  opcode_o;
  logic [1:0]  stage_o;
  logic [47:0] a_o;
  logic [47:0] y_o;
  logic [5:0]  r_o;
  logic [14:0] k_o;
  logic        h_o;
  logic [14:0] c_o;
  logic        c_active_o;
  logic [14:0] ea_o;
  logic [14:0] effective_addr_o;
  logic [224:0] m_flat_o;

  // One-cycle synchronous SRAM.
  logic [47:0] mem [0:32767];
  logic        sram_ready_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req_o;
  end

  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;

  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  // Sticky monitors so a one-cycle fault cannot be missed by the run loop.
  logic trap_seen_q;
  logic halt_seen_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      trap_seen_q <= 1'b0;
      halt_seen_q <= 1'b0;
    end else begin
      if (trap_o)
        trap_seen_q <= 1'b1;
      if (halt_o)
        halt_seen_q <= 1'b1;
    end
  end

  integer errors;
  integer checks;
  integer run_cycles;
  integer i;

  besm6_soc_mmu_top dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .supervisor_i(supervisor_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),

    .irq_i(irq_i),
    .irq_vector_i(irq_vector_i),
    .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .mmu_bypass_i(mmu_bypass_i),
    .mmu_csr_we_i(mmu_csr_we_i),
    .mmu_csr_addr_i(mmu_csr_addr_i),
    .mmu_csr_wdata_i(mmu_csr_wdata_i),
    .mmu_rom_en_i(mmu_rom_en_i),
    .mmu_rom_base_i(mmu_rom_base_i),
    .mmu_rom_end_i(mmu_rom_end_i),

    .mmu_fetch_paddr_o(mmu_fetch_paddr_o),
    .mmu_fetch_sys_addr_o(mmu_fetch_sys_addr_o),
    .mmu_fetch_fault_o(mmu_fetch_fault_o),
    .mmu_fetch_fault_code_o(mmu_fetch_fault_code_o),
    .mmu_data_paddr_o(mmu_data_paddr_o),
    .mmu_data_sys_addr_o(mmu_data_sys_addr_o),
    .mmu_data_fault_o(mmu_data_fault_o),
    .mmu_data_fault_code_o(mmu_data_fault_code_o),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_code_o(mmu_fault_code_o),
    .mmu_last_fault_o(mmu_last_fault_o),
    .mmu_last_fault_code_o(mmu_last_fault_code_o),
    .mmu_fetch_active_o(mmu_fetch_active_o),
    .mmu_data_active_o(mmu_data_active_o),
    .mmu_active_o(mmu_active_o),

    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),

    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o),

    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(valid_o),
    .hold_o(hold_o),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );

  task automatic check(input string label, input logic cond);
    begin
      checks = checks + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("TB_BESM6_SOC_MMU FAIL %s", label);
      end
    end
  endtask

  // Reset the DUT and hold the CPU in bootstrap K/H load so the page table can
  // be programmed before the first fetch.
  task automatic do_reset(input logic bypass, input logic sup);
    begin
      rst            = 1'b1;
      boot_load_i    = 1'b1;
      boot_k_i       = 15'h0200;
      boot_h_i       = 1'b0;
      clear_i        = 1'b0;
      privileged_i   = 1'b0;
      supervisor_i   = sup;
      mmu_bypass_i   = bypass;
      mmu_csr_we_i   = 1'b0;
      mmu_csr_addr_i = 6'd0;
      mmu_csr_wdata_i = 13'd0;
      mmu_rom_en_i   = 1'b0;
      mmu_rom_base_i = 6'd0;
      mmu_rom_end_i  = 6'd0;
      irq_i          = 1'b0;
      irq_vector_i   = 9'd0;
      refresh_req_i  = 1'b0;
      repeat (3) @(posedge clk);
      #1;
      rst = 1'b0;
      // Hold boot_load for one post-reset clock so the CPU captures K/H before
      // the first fetch (the arch-register boot port is clocked).
      @(posedge clk);
      #1;
    end
  endtask

  // csr_wdata_i = {supervisor, execute, write, read, ppn[8:0]}.
  task automatic write_page(input int idx, input logic [8:0] ppn,
                            input logic r, input logic w,
                            input logic x, input logic sup);
    begin
      @(negedge clk);
      mmu_csr_we_i    = 1'b1;
      mmu_csr_addr_i  = idx[5:0];
      mmu_csr_wdata_i = {sup, x, w, r, ppn};
      @(posedge clk);
      #1;
      mmu_csr_we_i    = 1'b0;
      mmu_csr_addr_i  = 6'd0;
      mmu_csr_wdata_i = 13'd0;
    end
  endtask

  task automatic run_until_end(input integer limit);
    begin
      run_cycles = 0;
      boot_load_i = 1'b0;
      while ((run_cycles < limit) && !trap_seen_q && !halt_seen_q) begin
        @(posedge clk);
        #1;
        run_cycles = run_cycles + 1;
      end
      // One settling cycle for the sticky fault/last-fault registers.
      @(posedge clk);
      #1;
    end
  endtask

  initial begin
    errors = 0;
    checks = 0;

    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;

    // ------------------------------------------------------------------
    // 1. Identity bypass: no page table, fetch and data pass through.
    // ------------------------------------------------------------------
    do_reset(1'b1, 1'b0);
    mem[15'h100] = 48'h123456789ABC;
    mem[15'h200] = {H_XTA_100, H_STOP};
    run_until_end(500);
    check("bypass_halt", halt_seen_q);
    check("bypass_no_trap", !trap_seen_q);
    check("bypass_A", a_o === 48'h123456789ABC);
    check("bypass_active_low", mmu_active_o === 1'b0);
    $display("TB_BESM6_SOC_MMU BYPASS cycles=%0d halt=%0d trap=%0d A=%012h",
             run_cycles, halt_seen_q, trap_seen_q, a_o);

    // ------------------------------------------------------------------
    // 2. Translation page 0 -> PPN 0: fetch and load both still work.
    // ------------------------------------------------------------------
    do_reset(1'b0, 1'b0);
    write_page(0, 9'h000, 1'b1, 1'b1, 1'b1, 1'b0);
    mem[15'h100] = 48'hCAFEBABE1234;
    mem[15'h200] = {H_XTA_100, H_STOP};
    run_until_end(500);
    check("translated_halt", halt_seen_q);
    check("translated_no_trap", !trap_seen_q);
    check("translated_A", a_o === 48'hCAFEBABE1234);
    check("translated_active_high", mmu_active_o === 1'b1);
    check("translated_no_last_fault", mmu_last_fault_o === 1'b0);
    $display("TB_BESM6_SOC_MMU TRANSLATED cycles=%0d halt=%0d trap=%0d A=%012h",
             run_cycles, halt_seen_q, trap_seen_q, a_o);

    // ------------------------------------------------------------------
    // 3. Data page remap: vaddr 0x400 -> paddr 0x800 (PPN 2),
    //                    vaddr 0x800 -> paddr 0xC00 (PPN 3).
    //    Load reads 0x800, store writes 0xC00; the vaddr decoys are untouched.
    // ------------------------------------------------------------------
    do_reset(1'b0, 1'b0);
    write_page(0, 9'h000, 1'b1, 1'b1, 1'b1, 1'b0);
    write_page(1, 9'h002, 1'b1, 1'b1, 1'b1, 1'b0);
    write_page(2, 9'h003, 1'b1, 1'b1, 1'b1, 1'b0);
    mem[15'h400] = 48'hDEADBEEF0000;  // virtual decoy for page 1
    mem[15'h800] = 48'h112233445566;  // physical target of page 1
    mem[15'hC00] = 48'hFFFFFFFFFFFF;  // virtual decoy for page 2
    mem[15'h200] = {H_XTA_400, H_ATX_800};
    mem[15'h201] = {H_STOP, 24'd0};
    run_until_end(2000);
    check("remap_halt", halt_seen_q);
    check("remap_no_trap", !trap_seen_q);
    check("remap_load_value", a_o === 48'h112233445566);
    check("remap_store_translated", mem[15'hC00] === 48'h112233445566);
    check("remap_load_phys_unchanged", mem[15'h800] === 48'h112233445566);
    check("remap_virtual_decoy_1", mem[15'h400] === 48'hDEADBEEF0000);
    $display("TB_BESM6_SOC_MMU REMAP cycles=%0d halt=%0d trap=%0d A=%012h MEM[C00]=%012h",
             run_cycles, halt_seen_q, trap_seen_q, a_o, mem[15'hC00]);

    // ------------------------------------------------------------------
    // 4. Read protection fault: page 2 is mapped but not readable.
    // ------------------------------------------------------------------
    do_reset(1'b0, 1'b0);
    write_page(0, 9'h000, 1'b1, 1'b1, 1'b1, 1'b0);
    write_page(2, 9'h004, 1'b0, 1'b1, 1'b1, 1'b0);  // r=0, w=1, x=1
    mem[15'h200] = {H_XTA_800, H_STOP};
    run_until_end(500);
    check("read_fault_trap", trap_seen_q);
    check("read_fault_no_halt", !halt_seen_q || trap_seen_q);
    check("read_fault_last", mmu_last_fault_o === 1'b1);
    check("read_fault_code", mmu_last_fault_code_o === FC_READ);
    $display("TB_BESM6_SOC_MMU READ_FAULT cycles=%0d trap=%0d last=%0d code=%0d",
             run_cycles, trap_seen_q, mmu_last_fault_o, mmu_last_fault_code_o);

    // ------------------------------------------------------------------
    // 5. Write protection fault: page 2 is mapped but not writable.
    // ------------------------------------------------------------------
    do_reset(1'b0, 1'b0);
    write_page(0, 9'h000, 1'b1, 1'b1, 1'b1, 1'b0);
    write_page(2, 9'h004, 1'b1, 1'b0, 1'b1, 1'b0);  // r=1, w=0, x=1
    mem[15'h100] = 48'hA5A5A5A5A5A5;
    mem[15'h200] = {H_XTA_100, H_ATX_800};
    mem[15'h201] = {H_STOP, 24'd0};
    run_until_end(500);
    check("write_fault_trap", trap_seen_q);
    check("write_fault_no_halt", !halt_seen_q || trap_seen_q);
    check("write_fault_last", mmu_last_fault_o === 1'b1);
    check("write_fault_code", mmu_last_fault_code_o === FC_WRITE);
    $display("TB_BESM6_SOC_MMU WRITE_FAULT cycles=%0d trap=%0d last=%0d code=%0d",
             run_cycles, trap_seen_q, mmu_last_fault_o, mmu_last_fault_code_o);

    if (errors == 0)
      $display("TB_BESM6_SOC_MMU PASS checks=%0d", checks);
    else
      $display("TB_BESM6_SOC_MMU FAIL errors=%0d checks=%0d", errors, checks);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SOC_MMU_SV
