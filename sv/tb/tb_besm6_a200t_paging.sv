// tb_besm6_a200t_paging - paged-MMU integration smoke test for the A200T SoC.
//
// Instantiates the shared besm6_soc_complete_top in PAGED_MMU=1 mode and drives
// the paging_enable_i / assignment_blocked_i / PTE/RP/RZ bundle directly (the
// same contract used by the A200T board top).  It checks PTE read-back,
// remapped fetch, data-copy modified-bit OR-merge, page-fault cause/address
// and the direct/identity fallback.  No OS, E70 swap or SD card is involved.
`ifndef TB_BESM6_A200T_PAGING_SV
`define TB_BESM6_A200T_PAGING_SV

module tb_besm6_a200t_paging;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear_i;
  logic        privileged_i;
  logic        boot_enable_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;

  logic        sram_req_o;
  logic        sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i;

  logic [47:0] mem [0:32767];
  logic        sram_ready_q;
  always_ff @(posedge clk or posedge rst) begin
    if (rst) sram_ready_q <= 1'b0;
    else     sram_ready_q <= sram_req_o;
  end
  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;
  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  logic        paging_enable_i;
  logic        mmu_bypass_i;
  logic        assignment_blocked_i;
  logic        protection_blocked_i;
  logic        pte_we_i;
  logic [4:0]  pte_index_i;
  logic [15:0] pte_wdata_i;
  logic [15:0] pte_rdata_o;
  logic        rp_we_i;
  logic [2:0]  rp_group_i;
  logic [47:0] rp_wdata_i;
  logic        rz_we_i;
  logic [1:0]  rz_group_i;
  logic [47:0] rz_wdata_i;
  logic        mmu_page_fault_o;
  logic [2:0]  mmu_page_fault_cause_o;
  logic [14:0] mmu_page_fault_addr_o;

  besm6_soc_complete_top #(
    .MEM_WORDS(32768),
    .PHYS_ADDR_W(15),
    .PAGED_MMU(1'b1)
  ) dut (
    .clk(clk),
    .rst(rst),
    .rst_repl_i({4{rst}}),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_enable_i(boot_enable_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),
    .uart_rx_i(1'b1),
    .paging_enable_i(paging_enable_i),
    .mmu_bypass_i(mmu_bypass_i),
    .assignment_blocked_i(assignment_blocked_i),
    .protection_blocked_i(protection_blocked_i),
    .pte_we_i(pte_we_i),
    .pte_index_i(pte_index_i),
    .pte_wdata_i(pte_wdata_i),
    .pte_rdata_o(pte_rdata_o),
    .rp_we_i(rp_we_i),
    .rp_group_i(rp_group_i),
    .rp_wdata_i(rp_wdata_i),
    .rz_we_i(rz_we_i),
    .rz_group_i(rz_group_i),
    .rz_wdata_i(rz_wdata_i),
    .mmu_page_fault_o(mmu_page_fault_o),
    .mmu_page_fault_cause_o(mmu_page_fault_cause_o),
    .mmu_page_fault_addr_o(mmu_page_fault_addr_o)
  );

  integer errors;
  integer cases;

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("A200T_PAGING_FAIL %s", msg);
      end
    end
  endtask

  task automatic pte_write(input logic [4:0] idx, input logic [15:0] wd);
    begin
      @(negedge clk);
      pte_we_i    = 1'b1;
      pte_index_i = idx;
      pte_wdata_i = wd;
      @(posedge clk); #1;
      pte_we_i    = 1'b0;
      pte_index_i = 5'd0;
      pte_wdata_i = 16'd0;
      @(negedge clk);
    end
  endtask

  task automatic pte_read(input logic [4:0] idx, output logic [15:0] rd);
    begin
      @(negedge clk);
      pte_index_i = idx;
      #1;
      rd = pte_rdata_o;
      @(negedge clk);
    end
  endtask

  logic [15:0] d;

  initial begin
    errors = 0;
    cases  = 0;
    clear_i = 1'b0;
    privileged_i = 1'b0;
    boot_enable_i = 1'b0;
    boot_load_i = 1'b1;       // hold CPU; no boot ROM copy in this test
    boot_k_i = 15'd0;
    boot_h_i = 1'b0;
    paging_enable_i = 1'b0;
    mmu_bypass_i = 1'b1;
    assignment_blocked_i = 1'b0;
    protection_blocked_i = 1'b0;
    pte_we_i = 1'b0;
    pte_index_i = 5'd0;
    pte_wdata_i = 16'd0;
    rp_we_i = 1'b0;
    rp_group_i = 3'd0;
    rp_wdata_i = 48'd0;
    rz_we_i = 1'b0;
    rz_group_i = 2'd0;
    rz_wdata_i = 48'd0;

    repeat (4) @(posedge clk);
    @(negedge clk); rst = 1'b0;
    repeat (2) @(posedge clk);

    // PTE0: present, r/w/x, ppn=0.  PTE1: same with ppn=2.
    pte_write(5'd0, 16'h08E0);
    pte_write(5'd1, 16'h08E2);
    pte_read(5'd0, d);
    chk(d == 16'h08E0, "PTE0 read-back");
    pte_read(5'd1, d);
    chk(d == 16'h08E2, "PTE1 read-back");

    // Direct/identity is the reset profile even with PTEs programmed.
    force dut.cpu_fetch_addr = 15'h0400;
    #1;
    chk(dut.fetch_mmu_paddr == 15'h0400, "direct mode identity");

    // Enable paging: vpage1 -> ppn2 = 0x800.
    paging_enable_i = 1'b1;
    mmu_bypass_i = 1'b0;
    #1;
    chk(dut.fetch_mmu_paddr == 15'h0800, "paged fetch vpage1 -> ppn2");
    release dut.cpu_fetch_addr;

    // A data-side write sets modified only in the data-copy MMU; the shared
    // top OR-merges it into the fetch-side PTE read.
    force dut.cpu_mem_addr  = 15'h0400;
    force dut.cpu_mem_req   = 1'b1;
    force dut.cpu_mem_write = 1'b1;
    @(posedge clk); #1;
    force dut.cpu_mem_req   = 1'b0;
    force dut.cpu_mem_write = 1'b0;
    release dut.cpu_mem_req;
    release dut.cpu_mem_write;
    release dut.cpu_mem_addr;
    pte_read(5'd1, d);
    chk(d[10] == 1'b1, "PTE read ORs data-copy modified bit");

    // Fetch to an unmapped page faults and latches cause/address.
    force dut.cpu_fetch_addr = 15'h0C00;
    force dut.cpu_fetch_req  = 1'b1;
    @(posedge clk); #1;
    force dut.cpu_fetch_req = 1'b0;
    release dut.cpu_fetch_req;
    release dut.cpu_fetch_addr;
    chk(mmu_page_fault_o == 1'b1, "page-fault latch valid");
    chk(mmu_page_fault_cause_o == 3'd1, "page-fault cause not-present");
    chk(mmu_page_fault_addr_o == 15'h0C00, "page-fault address latched");

    // Legacy direct mode must map identity again.
    paging_enable_i = 1'b0;
    mmu_bypass_i = 1'b1;
    force dut.cpu_fetch_addr = 15'h0400;
    #1;
    chk(dut.fetch_mmu_paddr == 15'h0400, "paging disabled -> identity");
    release dut.cpu_fetch_addr;

    repeat (4) @(negedge clk);
    if (errors == 0)
      $display("TB_BESM6_A200T_PAGING PASS cases=%0d", cases);
    else
      $display("TB_BESM6_A200T_PAGING FAIL errors=%0d cases=%0d",
               errors, cases);
    $finish;
  end
endmodule

`endif  // TB_BESM6_A200T_PAGING_SV
