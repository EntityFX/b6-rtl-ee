// Self-checking testbench for besm6_mmu_rp (the real BESM-6 РП/РЗ MMU).
//
// Two checker instances run the same directed sequence with different physical
// widths:
//   * PADDR_W = 17 (default, 128 Kwords, 7-bit PPN)
//   * PADDR_W = 20 (1 Mword, full 10-bit PPN, exercises the scattered high
//     page-number bits)
//
// Coverage is the material in docs/Memory_Mapping.md / docs/Peripherals.md:
//   * reset: РП/РЗ zero, every virtual page non-executable in user mode
//   * user fetch protection by "РП entry == 0"; supervisor fetch physical and
//     unchecked, ignoring mapping and БлП
//   * data mapped iff !БлП regardless of mode; RP=0 aliases physical page 0
//   * РЗ operand protection, applies to supervisor too; БлЗ override
//   * ТО-8 exemption: supervisor + БлП + addr < 010
//   * worked example: map virtual page 1 -> physical page 3 (reg 020)
//   * worked example: close virtual page 1 (acc bit 22, reg 030) -> oprnd_prot
//     with fault_page = 1; open all with four zero writes
//   * 15-bit truncation and the max physical page
//   * bit-16 "already physical" tag (phys_in / paddr_phys)
//   * exact РП scatter packing and РЗ byte packing
//
// Optional golden-model vectors: when compiled with -DMMU_RP_VECTORS and an
// include directory containing mmu_rp_vectors.svh, the 17-bit checker also
// executes Python-generated `write_reg`/`expect` calls.  The vector file is
// produced by tests/test_besm6_mmu_rp.py from its pure-Python golden model.
`ifndef BESM6_MMU_RP_TB_SV
`define BESM6_MMU_RP_TB_SV

module mmu_rp_checker #(
  parameter int  PADDR_W     = 17,
  parameter bit  RUN_VECTORS = 1'b0
) (
  input  logic clk,
  output int   errors,
  output int   checks,
  output logic done
);
  localparam int PPN_W = PADDR_W - 10;

  localparam logic [1:0] FK_NONE       = 2'd0;
  localparam logic [1:0] FK_INSN_PROT  = 2'd1;
  localparam logic [1:0] FK_OPRND_PROT = 2'd2;

  logic rst;
  logic clear;

  logic        reg_we;
  logic [5:0]  reg_sel;
  logic [47:0] reg_data;

  logic [14:0] vaddr;
  logic        is_fetch;
  logic        is_write;
  logic        supervisor;
  logic        mmap_disable;
  logic        prot_disable;
  logic        phys_in;

  logic [PADDR_W-1:0] paddr;
  logic               paddr_phys;
  logic               fault;
  logic [1:0]         fault_kind;
  logic [4:0]         fault_page;

  besm6_mmu_rp #(.PADDR_W(PADDR_W)) dut (
    .clk(clk), .rst(rst), .clear(clear),
    .reg_we(reg_we), .reg_sel(reg_sel), .reg_data(reg_data),
    .vaddr(vaddr), .is_fetch(is_fetch), .is_write(is_write),
    .supervisor(supervisor), .mmap_disable(mmap_disable),
    .prot_disable(prot_disable), .phys_in(phys_in),
    .paddr(paddr), .paddr_phys(paddr_phys), .fault(fault),
    .fault_kind(fault_kind), .fault_page(fault_page)
  );

  // ---- Packing helpers (must mirror docs/Peripherals.md exactly) --------
  function automatic logic [47:0] pack_rp(
    input logic [9:0] p0,
    input logic [9:0] p1,
    input logic [9:0] p2,
    input logic [9:0] p3
  );
    logic [9:0] p [0:3];
    logic [47:0] v;
    begin
      p[0] = p0; p[1] = p1; p[2] = p2; p[3] = p3;
      v = 48'd0;
      for (int j = 0; j < 4; j++) begin
        v[5*j +: 5] = p[j][4:0];
        v[28 + j]   = p[j][5];
        v[32 + j]   = p[j][6];
        v[36 + j]   = p[j][7];
        v[40 + j]   = p[j][8];
        v[44 + j]   = p[j][9];
      end
      pack_rp = v;
    end
  endfunction

  function automatic logic [47:0] pack_rz(input logic [7:0] bits);
    pack_rz = 48'(bits) << 20;   // accumulator bits 21..28
  endfunction

  function automatic logic [PADDR_W-1:0] mapped_pa(
    input int ppn, input int off
  );
    mapped_pa = PADDR_W'((ppn << 10) | (off & 10'h3FF));
  endfunction

  function automatic logic [PADDR_W-1:0] ident_pa(input logic [14:0] a);
    ident_pa = PADDR_W'(a);
  endfunction

  // ---- Directed-test plumbing ------------------------------------------
  task automatic idle_inputs;
    begin
      vaddr        = 15'd0;
      is_fetch     = 1'b0;
      is_write     = 1'b0;
      supervisor   = 1'b0;
      mmap_disable = 1'b1;
      prot_disable = 1'b1;
      phys_in      = 1'b0;
    end
  endtask

  task automatic write_reg(input logic [5:0] sel, input logic [47:0] data);
    begin
      idle_inputs;
      @(negedge clk);
      reg_we   = 1'b1;
      reg_sel  = sel;
      reg_data = data;
      @(posedge clk);
      #1;
      reg_we   = 1'b0;
      reg_sel  = 6'd0;
      reg_data = 48'd0;
    end
  endtask

  task automatic pulse_clear;
    begin
      idle_inputs;
      @(negedge clk);
      clear = 1'b1;
      @(posedge clk);
      #1;
      clear = 1'b0;
    end
  endtask

  task automatic check_pack(input string label,
                            input logic [47:0] got,
                            input logic [47:0] exp);
    begin
      checks = checks + 1;
      if (got !== exp) begin
        errors = errors + 1;
        $display("FAIL %s got=%012h exp=%012h", label, got, exp);
      end
    end
  endtask

  // One translation/protection query.  fault_page is always the page index of
  // the request; on a fault it is the page the hardware reports (ГРП 5..9).
  task automatic xcheck(
    input string label,
    input logic [14:0] va,
    input logic f,
    input logic w,
    input logic sup,
    input logic mmap_dis,
    input logic prot_dis,
    input logic physin,
    input logic exp_fault,
    input logic [1:0] exp_kind,
    input logic [PADDR_W-1:0] exp_pa,
    input logic exp_phys
  );
    logic [4:0] exp_page;
    begin
      vaddr        = va;
      is_fetch     = f;
      is_write     = w;
      supervisor   = sup;
      mmap_disable = mmap_dis;
      prot_disable = prot_dis;
      phys_in      = physin;
      exp_page     = va[14:10];
      #1;

      checks = checks + 1;
      if (fault !== exp_fault) begin
        errors = errors + 1;
        $display("FAIL %s fault=%b exp=%b kind=%0d", label, fault,
                 exp_fault, fault_kind);
      end else if (fault_kind !== exp_kind) begin
        errors = errors + 1;
        $display("FAIL %s kind=%0d exp=%0d fault=%b", label, fault_kind,
                 exp_kind, fault);
      end else if (fault_page !== exp_page) begin
        errors = errors + 1;
        $display("FAIL %s page=%0d exp=%0d", label, fault_page, exp_page);
      end else if (paddr !== exp_pa) begin
        errors = errors + 1;
        $display("FAIL %s paddr=%05h exp=%05h fault=%b", label, paddr,
                 exp_pa, fault);
      end else if (paddr_phys !== exp_phys) begin
        errors = errors + 1;
        $display("FAIL %s phys=%b exp=%b", label, paddr_phys, exp_phys);
      end
    end
  endtask

  function automatic logic [9:0] ppn_max();
    ppn_max = (10'd1 << PPN_W) - 10'd1;
  endfunction

  initial begin
    errors = 0;
    checks = 0;
    done   = 1'b0;

    rst          = 1'b1;
    clear        = 1'b0;
    reg_we       = 1'b0;
    reg_sel      = 6'd0;
    reg_data     = 48'd0;
    idle_inputs;

    repeat (4) @(posedge clk);
    rst = 1'b0;
    #1;

    $display("CFG %0d/%0d START", PADDR_W, PPN_W);

    // ---- РП/РЗ packing contract ------------------------------------------
    check_pack("pack_rp_page1_eq_3", pack_rp(10'd0, 10'd3, 10'd0, 10'd0),
               48'd3 << 5);
    check_pack("pack_rz_close_page1", pack_rz(8'h02), 48'h2 << 20);
    check_pack("pack_rz_all_byte",    pack_rz(8'hFF), 48'hFF << 20);
    check_pack("pack_rp_p0_bit5", pack_rp(10'h020, 10'd0, 10'd0, 10'd0),
               48'd1 << 28);
    check_pack("pack_rp_p1_bit5", pack_rp(10'd0, 10'h020, 10'd0, 10'd0),
               48'd1 << 29);
    check_pack("pack_rp_p3_bit9", pack_rp(10'd0, 10'd0, 10'd0, 10'h200),
               48'd1 << 47);
    check_pack("pack_rp_p2_bit8", pack_rp(10'd0, 10'd0, 10'h100, 10'd0),
               48'd1 << 42);

    // ---- Reset state ------------------------------------------------------
    // NB: virtual page p starts at word address p * 00400 (octal), i.e.
    // 0x0400 for page 1 -- the doc's octal "02000" is hex 0x0400.
    xcheck("reset_user_fetch_p0", 15'h0000, 1'b1, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b1, FK_INSN_PROT, '0, 1'b0);
    xcheck("reset_user_fetch_p1", 15'h0400, 1'b1, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b1, FK_INSN_PROT, '0, 1'b0);
    xcheck("reset_sup_fetch_p0", 15'h0000, 1'b1, 1'b0, 1'b1, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h0000), 1'b1);
    xcheck("reset_sup_fetch_p1", 15'h0400, 1'b1, 1'b0, 1'b1, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h0400), 1'b1);
    // RP=0 does not stop data: it aliases physical page 0.
    xcheck("reset_data_p1_read", 15'h0405, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(0, 16'h5), 1'b0);
    xcheck("reset_data_p1_write", 15'h0406, 1'b0, 1'b1, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(0, 16'h6), 1'b0);

    // ---- Effective PPN is masked to PADDR_W-10 ---------------------------
    // A descriptor whose only set bits lie above the configured physical
    // width is the zero sentinel: non-executable, and data aliases page 0.
    if (PPN_W < 10) begin
      write_reg(6'o20, pack_rp(10'h080, 10'd0, 10'd0, 10'd0));
      xcheck("masked_ppn_fetch_fault", 15'h0000, 1'b1, 1'b0, 1'b0, 1'b0,
             1'b0, 1'b0, 1'b1, FK_INSN_PROT, '0, 1'b0);
      xcheck("masked_ppn_data_alias0", 15'h0005, 1'b0, 1'b0, 1'b0, 1'b0,
             1'b0, 1'b0, 1'b0, FK_NONE, mapped_pa(0, 16'h5), 1'b0);
    end

    // ---- Worked example: map virtual page 1 -> physical page 3 -----------
    write_reg(6'o20, pack_rp(10'd0, 10'd3, 10'd0, 10'd0));
    xcheck("map_p1_user_fetch", 15'h0400, 1'b1, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h000), 1'b0);
    xcheck("map_p1_user_read", 15'h042A, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h02A), 1'b0);
    xcheck("map_p1_user_write", 15'h042B, 1'b0, 1'b1, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h02B), 1'b0);
    xcheck("map_p1_sup_fetch_identity", 15'h0400, 1'b1, 1'b0, 1'b1, 1'b0,
           1'b0, 1'b0, 1'b0, FK_NONE, ident_pa(15'h0400), 1'b1);
    xcheck("map_p1_sup_read_mapped", 15'h042A, 1'b0, 1'b0, 1'b1, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h02A), 1'b0);
    xcheck("map_p1_sup_read_phys", 15'h042A, 1'b0, 1'b0, 1'b1, 1'b1, 1'b0,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h042A), 1'b1);

    // ---- Worked example: close virtual page 1 (acc bit 22, reg 030) ------
    write_reg(6'o30, pack_rz(8'h02));
    xcheck("close_p1_user_read", 15'h0400, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b1, FK_OPRND_PROT, '0, 1'b0);
    xcheck("close_p1_user_write", 15'h0400, 1'b0, 1'b1, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b1, FK_OPRND_PROT, '0, 1'b0);
    // РЗ never affects an instruction fetch.
    xcheck("close_p1_user_fetch_ok", 15'h0400, 1'b1, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h000), 1'b0);
    // РЗ applies to the supervisor too.
    xcheck("close_p1_sup_read_fault", 15'h0400, 1'b0, 1'b0, 1'b1, 1'b0,
           1'b0, 1'b0, 1'b1, FK_OPRND_PROT, '0, 1'b0);
    xcheck("close_p1_sup_read_blocked", 15'h0400, 1'b0, 1'b0, 1'b1, 1'b0,
           1'b1, 1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h000), 1'b0);
    xcheck("close_p1_user_read_blocked", 15'h0400, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b1, 1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h000), 1'b0);

    // ---- Worked example: open all (four zero writes) ---------------------
    write_reg(6'o30, 48'd0);
    write_reg(6'o31, 48'd0);
    write_reg(6'o32, 48'd0);
    write_reg(6'o33, 48'd0);
    xcheck("open_all_p1_read", 15'h0400, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(3, 16'h000), 1'b0);

    // ---- БлП: data physical in both modes, РЗ still checked --------------
    xcheck("blp_user_read_phys", 15'h0400, 1'b0, 1'b0, 1'b0, 1'b1, 1'b0,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h0400), 1'b1);
    xcheck("blp_sup_read_phys", 15'h0400, 1'b0, 1'b0, 1'b1, 1'b1, 1'b0,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h0400), 1'b1);

    // Close physical page 0 (РЗ group 0, acc bit 21).
    write_reg(6'o30, pack_rz(8'h01));
    // ТО-8: supervisor + БлП + addr < 010 is exempt.
    xcheck("to8_exempt_addr5", 15'h0005, 1'b0, 1'b0, 1'b1, 1'b1, 1'b0,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h0005), 1'b1);
    xcheck("to8_fault_addr10", 15'h0010, 1'b0, 1'b0, 1'b1, 1'b1, 1'b0,
           1'b0, 1'b1, FK_OPRND_PROT, '0, 1'b1);
    xcheck("to8_prot_off_addr10", 15'h0010, 1'b0, 1'b0, 1'b1, 1'b1, 1'b1,
           1'b0, 1'b0, FK_NONE, ident_pa(15'h0010), 1'b1);
    // Physical page 0 is not exempt for a user data access.
    xcheck("to8_user_addr5_fault", 15'h0005, 1'b0, 1'b0, 1'b0, 1'b1, 1'b0,
           1'b0, 1'b1, FK_OPRND_PROT, '0, 1'b1);
    write_reg(6'o30, 48'd0);

    // ---- 15-bit truncation and the maximum physical page ----------------
    write_reg(6'o27, pack_rp(10'd0, 10'd0, 10'd0, ppn_max()));
    xcheck("trunc_p31_read", 15'h7FFF, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(ppn_max(), 16'h3FF), 1'b0);
    xcheck("trunc_p31_page_start", 15'h7C00, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(ppn_max(), 16'h000), 1'b0);
    xcheck("trunc_sup_fetch_identity", 15'h7FFF, 1'b1, 1'b0, 1'b1, 1'b0,
           1'b0, 1'b0, 1'b0, FK_NONE, ident_pa(15'h7FFF), 1'b1);

    // ---- bit-16 "already physical" tag ----------------------------------
    xcheck("bit16_user_read_passthru", 15'h0400, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b1, 1'b0, FK_NONE, ident_pa(15'h0400), 1'b1);
    xcheck("bit16_user_fetch_passthru", 15'h0400, 1'b1, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b1, 1'b0, FK_NONE, ident_pa(15'h0400), 1'b1);

    // ---- Soft clear zeroes РП and РЗ ------------------------------------
    write_reg(6'o20, pack_rp(10'd0, 10'd3, 10'd0, 10'd0));
    write_reg(6'o30, pack_rz(8'h02));
    pulse_clear;
    xcheck("clear_rp_fetch_fault", 15'h0400, 1'b1, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, 1'b1, FK_INSN_PROT, '0, 1'b0);
    xcheck("clear_rz_data_open", 15'h0405, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
           1'b0, 1'b0, FK_NONE, mapped_pa(0, 16'h5), 1'b0);

    // ---- High page numbers: bit 10 of the PPN is packed at acc bit 45 ---
    if (PPN_W >= 10) begin
      // group 3 covers pages 12..15; p1 = page 13, p2 = page 14.
      write_reg(6'o23, pack_rp(10'd0, 10'h2A5, 10'h3FF, 10'd0));
      xcheck("highppn_p13", 15'h3400, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
             1'b0, 1'b0, FK_NONE, mapped_pa(16'h2A5, 16'h000), 1'b0);
      xcheck("highppn_p14_max", 15'h3955, 1'b0, 1'b0, 1'b0, 1'b0, 1'b0,
             1'b0, 1'b0, FK_NONE, mapped_pa(10'h3FF, 16'h155), 1'b0);
      xcheck("highppn_p13_fetch", 15'h3400, 1'b1, 1'b0, 1'b0, 1'b0, 1'b0,
             1'b0, 1'b0, FK_NONE, mapped_pa(16'h2A5, 16'h000), 1'b0);
    end

    idle_inputs;
    #1;

`ifdef MMU_RP_VECTORS
    if (RUN_VECTORS) begin
      run_golden_vectors;
    end
`endif

    idle_inputs;
    #1;

    if (errors == 0) begin
      $display("CFG %0d PASS checks=%0d", PADDR_W, checks);
    end else begin
      $display("CFG %0d FAIL errors=%0d checks=%0d", PADDR_W, errors, checks);
    end
    done = 1'b1;
  end

`ifdef MMU_RP_VECTORS
  // Python golden-model vectors.  `write_reg` and `expect` are above.
  `include "mmu_rp_vectors.svh"
`endif

endmodule

module tb_besm6_mmu_rp;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  int   err17, chk17;
  int   err20, chk20;
  logic done17, done20;

  mmu_rp_checker #(
    .PADDR_W(17), .RUN_VECTORS(1'b1)
  ) c17 (
    .clk(clk), .errors(err17), .checks(chk17), .done(done17)
  );

  mmu_rp_checker #(
    .PADDR_W(20), .RUN_VECTORS(1'b0)
  ) c20 (
    .clk(clk), .errors(err20), .checks(chk20), .done(done20)
  );

  initial begin
    wait (done17 && done20);
    #1;
    if ((err17 + err20) == 0) begin
      $display("TB_BESM6_MMU_RP PASS checks=%0d", chk17 + chk20);
    end else begin
      $display("TB_BESM6_MMU_RP FAIL errors=%0d checks=%0d",
               err17 + err20, chk17 + chk20);
    end
    $finish;
  end
endmodule

`endif  // BESM6_MMU_RP_TB_SV
