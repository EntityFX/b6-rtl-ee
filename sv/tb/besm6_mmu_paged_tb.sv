// Self-checking testbench for besm6_mmu_paged.
//
// Three checker instances run the same directed sequence with the three
// physical-memory profiles: 32 pages (15-bit paddr), 64 pages (16-bit), and
// 128 pages (17-bit).  Coverage:
//   * reset (all PTEs not present) and assignment_blocked compatibility
//   * PTE CSR round-trip, paged identity/remap/max-PPN translation
//   * not-present, protection, supervisor and ROM-write faults
//   * referenced/modified updates
//   * protection_blocked, supervisor pages, assignment_blocked bypass
//   * RZ operand protection and RP assignment-group import
//   * soft clear of PTEs and RZ
`ifndef BESM6_MMU_PAGED_TB_SV
`define BESM6_MMU_PAGED_TB_SV

module mmu_paged_checker #(
  parameter int PAGE_SIZE   = 1024,
  parameter int VIRT_PAGES  = 32,
  parameter int PHYS_PAGES  = 32,
  parameter int PHYS_ADDR_W = 15
) (
  input  logic clk,
  output int   errors,
  output int   checks,
  output logic done
);
  localparam int OFFSET_W = $clog2(PAGE_SIZE);
  localparam int VPN_W    = $clog2(VIRT_PAGES);
  localparam int PPN_W    = $clog2(PHYS_PAGES);

  localparam int P_PPN     = 0;
  localparam int P_R       = PPN_W;
  localparam int P_W       = PPN_W + 1;
  localparam int P_X       = PPN_W + 2;
  localparam int P_SUP     = PPN_W + 3;
  localparam int P_REF     = PPN_W + 4;
  localparam int P_MOD     = PPN_W + 5;
  localparam int P_PRESENT = PPN_W + 6;

  localparam logic [2:0] FC_NONE        = 3'd0;
  localparam logic [2:0] FC_NOT_PRESENT = 3'd1;
  localparam logic [2:0] FC_PROTECTION  = 3'd2;
  localparam logic [2:0] FC_SUPERVISOR  = 3'd3;
  localparam logic [2:0] FC_ROM_WRITE   = 3'd4;
  localparam logic [2:0] FC_BAD_ACCESS  = 3'd5;

  // Virtual page 30 is never mapped by this testbench; it is the idle access.
  localparam logic [14:0] IDLE_VA = 15'h7800;

  logic rst;
  logic clear_i;

  logic [14:0] vaddr_i;
  logic        fetch_i;
  logic        write_i;
  logic        supervisor_i;
  logic        assignment_blocked_i;
  logic        protection_blocked_i;

  logic [PHYS_ADDR_W-1:0] paddr_o;
  logic                   fault_o;
  logic [2:0]             fault_cause_o;
  logic [14:0]            fault_addr_o;

  logic                          pte_we_i;
  logic [$clog2(VIRT_PAGES)-1:0] pte_index_i;
  logic [15:0]                   pte_wdata_i;
  logic [15:0]                   pte_rdata_o;

  logic        rp_we_i;
  logic [2:0]  rp_group_i;
  logic [47:0] rp_wdata_i;

  logic        rz_we_i;
  logic [1:0]  rz_group_i;
  logic [47:0] rz_wdata_i;

  logic                          rom_en_i;
  logic [$clog2(VIRT_PAGES)-1:0] rom_base_i;
  logic [$clog2(VIRT_PAGES)-1:0] rom_end_i;

  besm6_mmu_paged #(
    .PAGE_SIZE(PAGE_SIZE),
    .VIRT_PAGES(VIRT_PAGES),
    .PHYS_PAGES(PHYS_PAGES),
    .PHYS_ADDR_W(PHYS_ADDR_W)
  ) dut (
    .clk(clk), .rst(rst), .clear_i(clear_i),
    .vaddr_i(vaddr_i), .fetch_i(fetch_i), .write_i(write_i),
    .supervisor_i(supervisor_i),
    .assignment_blocked_i(assignment_blocked_i),
    .protection_blocked_i(protection_blocked_i),
    .paddr_o(paddr_o), .fault_o(fault_o),
    .fault_cause_o(fault_cause_o), .fault_addr_o(fault_addr_o),
    .pte_we_i(pte_we_i), .pte_index_i(pte_index_i),
    .pte_wdata_i(pte_wdata_i), .pte_rdata_o(pte_rdata_o),
    .rp_we_i(rp_we_i), .rp_group_i(rp_group_i), .rp_wdata_i(rp_wdata_i),
    .rz_we_i(rz_we_i), .rz_group_i(rz_group_i), .rz_wdata_i(rz_wdata_i),
    .rom_en_i(rom_en_i), .rom_base_i(rom_base_i), .rom_end_i(rom_end_i)
  );

  function automatic logic [15:0] pte_make(
    input int   ppn,
    input logic r,
    input logic w,
    input logic x,
    input logic sup,
    input logic refd,
    input logic mod,
    input logic present
  );
    logic [15:0] v;
    begin
      v = 16'h0000;
      v[P_PPN +: PPN_W] = ppn;
      v[P_R]       = r;
      v[P_W]       = w;
      v[P_X]       = x;
      v[P_SUP]     = sup;
      v[P_REF]     = refd;
      v[P_MOD]     = mod;
      v[P_PRESENT] = present;
      pte_make = v;
    end
  endfunction

  function automatic logic [PHYS_ADDR_W-1:0] pa(
    input int ppn, input int off
  );
    pa = PHYS_ADDR_W'((ppn * PAGE_SIZE) + off);
  endfunction

  function automatic logic [PHYS_ADDR_W-1:0] direct_pa(
    input logic [14:0] a
  );
    direct_pa = PHYS_ADDR_W'(a);
  endfunction

  task automatic idle_inputs;
    begin
      vaddr_i      = IDLE_VA;
      fetch_i      = 1'b0;
      write_i      = 1'b0;
      supervisor_i = 1'b0;
    end
  endtask

  task automatic write_pte(input int idx, input logic [15:0] data);
    begin
      idle_inputs;
      @(negedge clk);
      pte_we_i    = 1'b1;
      pte_index_i = idx[VPN_W-1:0];
      pte_wdata_i = data;
      @(posedge clk);
      #1;
      pte_we_i    = 1'b0;
    end
  endtask

  task automatic write_rp(input int group, input logic [47:0] data);
    begin
      idle_inputs;
      @(negedge clk);
      rp_we_i    = 1'b1;
      rp_group_i = group[2:0];
      rp_wdata_i = data;
      @(posedge clk);
      #1;
      rp_we_i    = 1'b0;
    end
  endtask

  task automatic write_rz(input int group, input logic [47:0] data);
    begin
      idle_inputs;
      @(negedge clk);
      rz_we_i    = 1'b1;
      rz_group_i = group[1:0];
      rz_wdata_i = data;
      @(posedge clk);
      #1;
      rz_we_i    = 1'b0;
    end
  endtask

  task automatic pulse_clear;
    begin
      idle_inputs;
      @(negedge clk);
      clear_i = 1'b1;
      @(posedge clk);
      #1;
      clear_i = 1'b0;
    end
  endtask

  // Sample the current access at the next clock edge (for ref/mod updates),
  // then park the request on the never-mapped idle page.
  task automatic commit;
    begin
      @(posedge clk);
      #1;
      idle_inputs;
    end
  endtask

  task automatic read_pte(input int idx, output logic [15:0] data);
    begin
      idle_inputs;
      pte_index_i = idx[VPN_W-1:0];
      #1;
      data = pte_rdata_o;
    end
  endtask

  task automatic expect_pte(input string label, input int idx,
                            input logic [15:0] exp);
    logic [15:0] got;
    begin
      read_pte(idx, got);
      checks = checks + 1;
      if (got !== exp) begin
        errors = errors + 1;
        $display("FAIL %s pte[%0d]=%04h exp=%04h", label, idx, got, exp);
      end
    end
  endtask

  task automatic check(
    input string label,
    input logic [14:0] va,
    input logic f,
    input logic w,
    input logic sup,
    input logic exp_fault,
    input logic [2:0] exp_cause,
    input logic [PHYS_ADDR_W-1:0] exp_pa
  );
    begin
      vaddr_i      = va;
      fetch_i      = f;
      write_i      = w;
      supervisor_i = sup;
      #1;

      checks = checks + 1;
      if (fault_o !== exp_fault) begin
        errors = errors + 1;
        $display("FAIL %s fault=%b exp=%b cause=%0d", label, fault_o,
                 exp_fault, fault_cause_o);
      end else if (fault_cause_o !== exp_cause) begin
        errors = errors + 1;
        $display("FAIL %s cause=%0d exp=%0d fault=%b", label,
                 fault_cause_o, exp_cause, fault_o);
      end else if (!exp_fault && (paddr_o !== exp_pa)) begin
        errors = errors + 1;
        $display("FAIL %s paddr=%05h exp=%05h", label, paddr_o, exp_pa);
      end else if (exp_fault && (paddr_o !== '0)) begin
        errors = errors + 1;
        $display("FAIL %s faulted paddr=%05h exp=0", label, paddr_o);
      end

      if (fault_addr_o !== va) begin
        errors = errors + 1;
        $display("FAIL %s fault_addr=%05h exp=%05h", label, fault_addr_o, va);
      end
    end
  endtask

  logic [47:0] rp_val;

  initial begin
    errors = 0;
    checks = 0;
    done   = 1'b0;

    rst                 = 1'b1;
    clear_i             = 1'b0;
    vaddr_i             = IDLE_VA;
    fetch_i             = 1'b0;
    write_i             = 1'b0;
    supervisor_i        = 1'b0;
    assignment_blocked_i = 1'b1;
    protection_blocked_i = 1'b0;
    pte_we_i            = 1'b0;
    pte_index_i         = '0;
    pte_wdata_i         = 16'h0000;
    rp_we_i             = 1'b0;
    rp_group_i          = 3'd0;
    rp_wdata_i          = 48'd0;
    rz_we_i             = 1'b0;
    rz_group_i          = 2'd0;
    rz_wdata_i          = 48'd0;
    rom_en_i            = 1'b0;
    rom_base_i          = '0;
    rom_end_i           = '0;

    repeat (4) @(posedge clk);
    rst = 1'b0;
    #1;

    $display("CFG %0d/%0d START", PHYS_PAGES, PHYS_ADDR_W);

    // ---- Compatibility: assignment_blocked = 1 is direct physical ---------
    check("direct_va0000", 15'h0000, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h0000));
    check("direct_va1234_read", 15'h1234, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h1234));
    check("direct_va3456_fetch", 15'h3456, 1'b1, 1'b0, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h3456));
    check("direct_va7fff_write", 15'h7FFF, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h7FFF));

    // ---- Paged reset: every PTE is not present ----------------------------
    assignment_blocked_i = 1'b0;
    #1;
    check("reset_p0_read", 15'h0000, 1'b0, 1'b0, 1'b0,
          1'b1, FC_NOT_PRESENT, '0);
    check("reset_p31_fetch_sup", 15'h7FFF, 1'b1, 1'b0, 1'b1,
          1'b1, FC_NOT_PRESENT, '0);

    // ---- PTE CSR round-trip, remap, ref/mod -------------------------------
    write_pte(0, pte_make(1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    expect_pte("pte0_roundtrip", 0,
               pte_make(1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    check("p0_read_0123", 15'h0123, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(1, 16'h0123));
    commit;
    expect_pte("p0_ref_after_read", 0,
               pte_make(1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b1, 1'b0, 1'b1));
    check("p0_write_03ff", 15'h03FF, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, pa(1, 16'h03FF));
    commit;
    expect_pte("p0_mod_after_write", 0,
               pte_make(1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b1, 1'b1, 1'b1));

    // ---- Paged identity, remap and maximum physical page ------------------
    write_pte(3, pte_make(3, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    check("p3_identity", 15'h0C2A, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(3, 16'h002A));

    write_pte(2, pte_make(5, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    check("p2_remap", 15'h082A, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(5, 16'h002A));

    write_pte(31, pte_make(PHYS_PAGES-1, 1'b1, 1'b1, 1'b1,
                           1'b0, 1'b0, 1'b0, 1'b1));
    check("p31_max_addr", 15'h7FFF, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(PHYS_PAGES-1, 16'h03FF));
    check("p31_max_fetch", 15'h7C00, 1'b1, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(PHYS_PAGES-1, 16'h0000));

    // ---- Not present, including the fault address -------------------------
    check("p4_not_present_read", 15'h1001, 1'b0, 1'b0, 1'b0,
          1'b1, FC_NOT_PRESENT, '0);
    check("p4_not_present_write_sup", 15'h1001, 1'b0, 1'b1, 1'b1,
          1'b1, FC_NOT_PRESENT, '0);

    // ---- PTE protection and protection_blocked ----------------------------
    write_pte(7, pte_make(7, 1'b1, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0, 1'b1));
    check("p7_read_ok", 15'h1C01, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(7, 1));
    check("p7_write_prot", 15'h1C02, 1'b0, 1'b1, 1'b0,
          1'b1, FC_PROTECTION, '0);
    check("p7_fetch_prot", 15'h1C03, 1'b1, 1'b0, 1'b0,
          1'b1, FC_PROTECTION, '0);
    protection_blocked_i = 1'b1;
    #1;
    check("p7_write_blocked", 15'h1C02, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, pa(7, 2));
    check("p7_fetch_blocked", 15'h1C03, 1'b1, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(7, 3));
    protection_blocked_i = 1'b0;
    #1;

    // ---- Supervisor-only page --------------------------------------------
    write_pte(8, pte_make(8, 1'b1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b1));
    check("p8_user_read_supfault", 15'h2000, 1'b0, 1'b0, 1'b0,
          1'b1, FC_SUPERVISOR, '0);
    check("p8_user_fetch_supfault", 15'h2001, 1'b1, 1'b0, 1'b0,
          1'b1, FC_SUPERVISOR, '0);
    check("p8_sup_read", 15'h2002, 1'b0, 1'b0, 1'b1,
          1'b0, FC_NONE, pa(8, 2));
    check("p8_sup_write", 15'h2003, 1'b0, 1'b1, 1'b1,
          1'b0, FC_NONE, pa(8, 3));

    // ---- RZ operand protection -------------------------------------------
    write_pte(9, pte_make(9, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    write_rz(1, 48'h000000000002);   // RZ1 bit 1 -> virtual page 9
    check("rz_p9_read_prot", 15'h2400, 1'b0, 1'b0, 1'b0,
          1'b1, FC_PROTECTION, '0);
    check("rz_p9_write_prot", 15'h2401, 1'b0, 1'b1, 1'b0,
          1'b1, FC_PROTECTION, '0);
    check("rz_p9_fetch_ok", 15'h2402, 1'b1, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(9, 2));
    protection_blocked_i = 1'b1;
    #1;
    check("rz_p9_read_blocked", 15'h2400, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(9, 0));
    protection_blocked_i = 1'b0;
    #1;
    write_rz(1, 48'h000000000000);

    // ---- RP assignment import: group 2 covers pages 8..11 -----------------
    for (int i = 8; i < 12; i++) begin
      write_pte(i, pte_make(0, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    end
    rp_val = 48'd0;
    rp_val[0*PPN_W +: PPN_W] = 1;
    rp_val[1*PPN_W +: PPN_W] = 2;
    rp_val[2*PPN_W +: PPN_W] = 3;
    rp_val[3*PPN_W +: PPN_W] = 4;
    write_rp(2, rp_val);
    expect_pte("rp_p8_ppn", 8,
               pte_make(1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    expect_pte("rp_p9_ppn", 9,
               pte_make(2, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    expect_pte("rp_p10_ppn", 10,
               pte_make(3, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    expect_pte("rp_p11_ppn", 11,
               pte_make(4, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    check("rp_p9_translate", 15'h2405, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(2, 5));

    // ---- ROM write window over virtual page 12 ---------------------------
    write_pte(12, pte_make(12, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    write_pte(13, pte_make(13, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    rom_en_i   = 1'b1;
    rom_base_i = 12;
    rom_end_i  = 12;
    #1;
    check("rom_p12_read_ok", 15'h3001, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(12, 1));
    check("rom_p12_write_fault", 15'h3002, 1'b0, 1'b1, 1'b0,
          1'b1, FC_ROM_WRITE, '0);
    check("rom_p12_sup_write_fault", 15'h3003, 1'b0, 1'b1, 1'b1,
          1'b1, FC_ROM_WRITE, '0);
    check("rom_p13_write_ok", 15'h3400, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, pa(13, 0));
    rom_en_i = 1'b0;
    #1;
    check("rom_off_p12_write_ok", 15'h3002, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, pa(12, 2));

    // ---- assignment_blocked bypasses PTEs, RZ and the ROM window ---------
    write_pte(3, pte_make(3, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    check("pre_direct_p3_read", 15'h0C00, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(3, 0));
    commit;
    expect_pte("pre_direct_p3_ref", 3,
               pte_make(3, 1'b1, 1'b1, 1'b1, 1'b0, 1'b1, 1'b0, 1'b1));

    write_rz(1, 48'h000000000002);   // protect page 9
    rom_en_i   = 1'b1;
    rom_base_i = 12;
    rom_end_i  = 12;
    assignment_blocked_i = 1'b1;
    #1;
    check("compat_p9_rz_ignored", 15'h2400, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h2400));
    check("compat_p12_rom_write", 15'h3000, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h3000));
    check("compat_p3_direct_write", 15'h0C01, 1'b0, 1'b1, 1'b0,
          1'b0, FC_NONE, direct_pa(15'h0C01));
    commit;
    expect_pte("compat_p3_mod_unchanged", 3,
               pte_make(3, 1'b1, 1'b1, 1'b1, 1'b0, 1'b1, 1'b0, 1'b1));
    assignment_blocked_i = 1'b0;
    rom_en_i = 1'b0;
    write_rz(1, 48'h000000000000);

    // ---- Soft clear removes PTEs and RZ ----------------------------------
    write_rz(1, 48'h000000000002);
    write_pte(0, pte_make(1, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    pulse_clear;
    expect_pte("clear_pte0_zero", 0, 16'h0000);
    check("clear_p0_not_present", 15'h0000, 1'b0, 1'b0, 1'b0,
          1'b1, FC_NOT_PRESENT, '0);
    write_pte(9, pte_make(9, 1'b1, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, 1'b1));
    check("clear_rz_p9_read_ok", 15'h2400, 1'b0, 1'b0, 1'b0,
          1'b0, FC_NONE, pa(9, 0));

    idle_inputs;
    #1;
    if (errors == 0) begin
      $display("CFG %0d PASS checks=%0d", PHYS_PAGES, checks);
    end else begin
      $display("CFG %0d FAIL errors=%0d checks=%0d",
               PHYS_PAGES, errors, checks);
    end
    done = 1'b1;
  end
endmodule

module tb_besm6_mmu_paged;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  int   err32,   chk32;
  int   err64,   chk64;
  int   err128,  chk128;
  logic done32,  done64,  done128;

  mmu_paged_checker #(
    .PHYS_PAGES(32), .PHYS_ADDR_W(15)
  ) c32 (
    .clk(clk), .errors(err32), .checks(chk32), .done(done32)
  );

  mmu_paged_checker #(
    .PHYS_PAGES(64), .PHYS_ADDR_W(16)
  ) c64 (
    .clk(clk), .errors(err64), .checks(chk64), .done(done64)
  );

  mmu_paged_checker #(
    .PHYS_PAGES(128), .PHYS_ADDR_W(17)
  ) c128 (
    .clk(clk), .errors(err128), .checks(chk128), .done(done128)
  );

  initial begin
    wait (done32 && done64 && done128);
    #1;
    if ((err32 + err64 + err128) == 0) begin
      $display("TB_BESM6_MMU_PAGED PASS checks=%0d",
               chk32 + chk64 + chk128);
    end else begin
      $display("TB_BESM6_MMU_PAGED FAIL errors=%0d checks=%0d",
               err32 + err64 + err128, chk32 + chk64 + chk128);
    end
    $finish;
  end
endmodule

`endif  // BESM6_MMU_PAGED_TB_SV
