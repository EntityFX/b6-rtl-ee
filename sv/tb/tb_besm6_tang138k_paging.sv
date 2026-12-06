// Directed integration test for the Tang paged-MMU wiring.
//
// Instantiates besm6_soc_complete_top with PAGED_MMU=1 and a 128K physical
// profile.  The CPU is held in external-load mode, then the test forces the
// internal data-request signals to walk PTE/translation/fault/RP/RZ paths.
// This checks the SoC-level CSR broadcast, PTE read OR merge and sticky
// page-fault latch that the Tang top exposes to a swap handler.
`timescale 1ns/1ps
`ifndef TB_BESM6_TANG138K_PAGING_SV
`define TB_BESM6_TANG138K_PAGING_SV

module tb_besm6_tang138k_paging;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  // SoC paged-MMU / CSR interface.
  logic        paging_enable;
  logic        mmu_bypass;
  logic        assignment_blocked;
  logic        protection_blocked;
  logic        pte_we;
  logic [4:0]  pte_index;
  logic [15:0] pte_wdata;
  logic [15:0] pte_rdata;
  logic        rp_we, rz_we;
  logic [2:0]  rp_group;
  logic [47:0] rp_wdata;
  logic [1:0]  rz_group;
  logic [47:0] rz_wdata;
  logic [16:0] data_paddr;
  logic        data_fault;
  logic [2:0]  data_fault_code;
  logic        page_fault;
  logic [2:0]  page_fault_cause;
  logic [14:0] page_fault_addr;

  logic        sram_ready = 1'b1;

  besm6_soc_complete_top #(
    .MEM_WORDS(131072),
    .PHYS_ADDR_W(17),
    .PAGED_MMU(1'b1)
  ) dut (
    .clk(clk),
    .rst(rst),
    .rst_repl_i({4{rst}}),
    .clear_i(1'b0),
    .privileged_i(1'b1),
    .boot_enable_i(1'b0),
    .boot_load_i(1'b1),
    .boot_k_i(15'd0),
    .boot_h_i(1'b0),
    .refresh_req_i(1'b0),
    .sram_ready_i(sram_ready),
    .sram_rdata_i(48'd0),
    .sram_error_i(1'b0),
    .uart_rx_i(1'b1),
    .mmu_bypass_i(mmu_bypass),
    .paging_enable_i(paging_enable),
    .assignment_blocked_i(assignment_blocked),
    .protection_blocked_i(protection_blocked),
    .pte_we_i(pte_we),
    .pte_index_i(pte_index),
    .pte_wdata_i(pte_wdata),
    .pte_rdata_o(pte_rdata),
    .rp_we_i(rp_we),
    .rp_group_i(rp_group),
    .rp_wdata_i(rp_wdata),
    .rz_we_i(rz_we),
    .rz_group_i(rz_group),
    .rz_wdata_i(rz_wdata),
    .mmu_data_paddr_o(data_paddr),
    .mmu_data_fault_o(data_fault),
    .mmu_data_fault_code_o(data_fault_code),
    .mmu_page_fault_o(page_fault),
    .mmu_page_fault_cause_o(page_fault_cause),
    .mmu_page_fault_addr_o(page_fault_addr)
  );

  integer failures = 0;
  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("PAGING FAIL: %s", what);
        failures = failures + 1;
      end
    end
  endtask

  task automatic pte_write(input [4:0] idx, input [15:0] data);
    begin
      @(negedge clk);
      pte_we = 1'b1;
      pte_index = idx;
      pte_wdata = data;
      @(negedge clk);
      pte_we = 1'b0;
    end
  endtask

  initial begin
    paging_enable     = 1'b1;
    mmu_bypass        = 1'b0;
    assignment_blocked= 1'b0;
    protection_blocked= 1'b0;
    pte_we            = 1'b0;
    pte_index         = 5'd0;
    pte_wdata         = 16'd0;
    rp_we             = 1'b0;
    rz_we             = 1'b0;
    rp_group          = 3'd0;
    rz_group          = 2'd0;
    rp_wdata          = 48'd0;
    rz_wdata          = 48'd0;

    repeat (8) @(posedge clk);
    rst = 1'b0;
    repeat (4) @(posedge clk);

    // PTE for virtual page 0: ppn=5, r/w/x=1, present=1.
    // PTE = {present, modified, referenced, supervisor, x, w, r, ppn[6:0]}
    pte_write(5'd0, 16'h2385);
    // Page 1 needs present/permissions before the RP import changes its PPN.
    pte_write(5'd1, 16'h2380);
    pte_index = 5'd0;  // PTE CSR read index back to page 0

    // Force a data read of vaddr 0x0041 (vpn 0, offset 0x41).
    force dut.cpu_mem_req   = 1'b1;
    force dut.cpu_mem_write = 1'b0;
    force dut.cpu_mem_addr  = 15'h0041;
    @(posedge clk);
    @(negedge clk);
    chk(!dut.data_fault_now, "mapped read has no fault");
    chk(data_paddr == 17'h1441, "mapped read paddr = ppn*1024 + offset");
    chk(pte_rdata[11] == 1'b1, "PTE referenced visible after read");

    // Forced write sets modified in the data copy; OR read must expose it.
    force dut.cpu_mem_write = 1'b1;
    @(posedge clk);
    @(negedge clk);
    chk(!dut.data_fault_now, "mapped write has no fault");
    chk(data_paddr == 17'h1441, "mapped write paddr");
    chk(pte_rdata[12] == 1'b1, "PTE modified visible after write");

    // RP import: group 0, four pages; page 1 gets ppn=9.
    @(negedge clk);
    rp_we = 1'b1;
    rp_group = 3'd0;
    rp_wdata = {6'd0, 7'd3, 7'd2, 7'd9, 7'd1};
    @(negedge clk);
    rp_we = 1'b0;
    force dut.cpu_mem_addr = 15'h0441; // vpn 1, offset 0x41
    @(posedge clk);
    @(negedge clk);
    chk(!dut.data_fault_now, "RP-imported page 1 is mapped");
    chk(data_paddr == 17'h2441, "RP ppn=9 maps vpn1 to 9*1024+0x41");

    // RZ import: group 0 bit 0 protects virtual page 0 for operands.
    @(negedge clk);
    rz_we = 1'b1;
    rz_group = 2'd0;
    rz_wdata = 48'h1;
    @(negedge clk);
    rz_we = 1'b0;
    force dut.cpu_mem_addr = 15'h0041;
    @(posedge clk);
    @(negedge clk);
    chk(dut.data_fault_now, "RZ-protected operand read faults");
    chk(data_fault_code == 3'd2, "RZ fault cause is protection");

    // Clear RZ, then make page 2 non-present and check the sticky latch.
    @(negedge clk);
    rz_we = 1'b1;
    rz_wdata = 48'h0;
    @(negedge clk);
    rz_we = 1'b0;
    pte_write(5'd2, 16'h0000);
    force dut.cpu_mem_addr = 15'h0841; // vpn 2, offset 0x41
    @(posedge clk);
    @(negedge clk);
    chk(dut.data_fault_now, "non-present page faults");
    chk(data_fault_code == 3'd1, "non-present cause");
    chk(page_fault, "page-fault latch is sticky");
    chk(page_fault_cause == 3'd1, "latched fault cause is non-present");
    chk(page_fault_addr == 15'h0841, "latched fault address");

    // Assignment-blocked compatibility restores direct physical addressing.
    force dut.cpu_mem_addr = 15'h0841;
    assignment_blocked = 1'b1;
    @(posedge clk);
    @(negedge clk);
    chk(!dut.data_fault_now, "assignment_blocked bypasses paging");
    chk(data_paddr == 17'h0841, "assignment_blocked direct paddr");

    release dut.cpu_mem_req;
    release dut.cpu_mem_write;
    release dut.cpu_mem_addr;

    if (failures == 0)
      $display("TB_BESM6_TANG138K_PAGING PASS");
    else
      $display("TB_BESM6_TANG138K_PAGING FAIL (%0d checks)", failures);
    $finish;
  end

  initial begin
    #1_000_000;
    $display("TB_BESM6_TANG138K_PAGING FAIL: timeout");
    $finish;
  end
endmodule

`endif  // TB_BESM6_TANG138K_PAGING_SV
