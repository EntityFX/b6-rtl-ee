// Directed testbench for besm6_mmu.
//
// Covers: reset/unmapped entries, mapped read/write/fetch, read/write/execute
// protection, supervisor-only pages and supervisor permission bypass, the ROM
// write window, the bring-up bypass map, and the documented address-0 rule.
//
// Address 0 is intentionally not special in the MMU: bypass mode passes 0
// through as paddr 0, and normal mode translates it through page 0 (the
// zero-operand read-zero/write-ignore rule stays in the CPU LSU / memory_if).
`ifndef TB_BESM6_MMU_SV
`define TB_BESM6_MMU_SV

module tb_besm6_mmu;
  localparam logic [1:0] AK_FETCH = 2'd0;
  localparam logic [1:0] AK_READ  = 2'd1;
  localparam logic [1:0] AK_WRITE = 2'd2;

  localparam logic [2:0] FC_NONE       = 3'd0;
  localparam logic [2:0] FC_UNMAPPED   = 3'd1;
  localparam logic [2:0] FC_SUPERVISOR = 3'd2;
  localparam logic [2:0] FC_ROM_WRITE  = 3'd3;
  localparam logic [2:0] FC_WRITE      = 3'd4;
  localparam logic [2:0] FC_READ       = 3'd5;
  localparam logic [2:0] FC_EXEC       = 3'd6;
  localparam logic [2:0] FC_BAD_ACCESS = 3'd7;

  logic        clk = 1'b0;
  logic        rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear_i;
  logic        csr_we_i;
  logic [5:0]  csr_addr_i;
  logic [12:0] csr_wdata_i;
  logic        bypass_i;
  logic [14:0] vaddr_i;
  logic [1:0]  access_i;
  logic        supervisor_i;
  logic        rom_en_i;
  logic [5:0]  rom_base_i;
  logic [5:0]  rom_end_i;

  logic [14:0] paddr_o;
  logic [23:0] sys_addr_o;
  logic        fault_o;
  logic [2:0]  fault_code_o;

  besm6_mmu dut (
    .clk(clk), .rst(rst), .clear_i(clear_i),
    .csr_we_i(csr_we_i), .csr_addr_i(csr_addr_i), .csr_wdata_i(csr_wdata_i),
    .bypass_i(bypass_i),
    .vaddr_i(vaddr_i), .access_i(access_i), .supervisor_i(supervisor_i),
    .rom_en_i(rom_en_i), .rom_base_i(rom_base_i), .rom_end_i(rom_end_i),
    .paddr_o(paddr_o), .sys_addr_o(sys_addr_o),
    .fault_o(fault_o), .fault_code_o(fault_code_o)
  );

  integer errors = 0;
  integer checks = 0;

  // csr_wdata_i = {supervisor, execute, write, read, ppn[8:0]}
  task automatic write_page(input int idx, input logic [8:0] ppn,
                            input logic r, input logic w,
                            input logic x, input logic sup);
    begin
      @(negedge clk);
      csr_we_i    = 1'b1;
      csr_addr_i  = idx[5:0];
      csr_wdata_i = {sup, x, w, r, ppn};
      @(posedge clk);
      #1;
      csr_we_i    = 1'b0;
      csr_addr_i  = 6'd0;
      csr_wdata_i = 13'd0;
    end
  endtask

  task automatic check(input string label,
                       input logic [14:0] vaddr,
                       input logic [1:0] kind,
                       input logic sup,
                       input logic exp_fault,
                       input logic [2:0] exp_code,
                       input logic [14:0] exp_paddr,
                       input logic [23:0] exp_sys);
    begin
      vaddr_i      = vaddr;
      access_i     = kind;
      supervisor_i = sup;
      #1;
      checks = checks + 1;
      if (fault_o !== exp_fault) begin
        errors = errors + 1;
        $display("FAIL %s fault=%b exp=%b code=%0d", label, fault_o, exp_fault,
                 fault_code_o);
      end else if (fault_code_o !== exp_code) begin
        errors = errors + 1;
        $display("FAIL %s code=%0d exp=%0d fault=%b", label, fault_code_o,
                 exp_code, fault_o);
      end else if (!exp_fault &&
                   (paddr_o !== exp_paddr || sys_addr_o !== exp_sys)) begin
        errors = errors + 1;
        $display("FAIL %s paddr=%05h exp=%05h sys=%06h exp=%06h",
                 label, paddr_o, exp_paddr, sys_addr_o, exp_sys);
      end else if (exp_fault && (paddr_o !== 15'd0 || sys_addr_o !== 24'd0)) begin
        errors = errors + 1;
        $display("FAIL %s faulted address not zero paddr=%05h sys=%06h",
                 label, paddr_o, sys_addr_o);
      end
    end
  endtask

  initial begin
    clear_i      = 1'b0;
    csr_we_i     = 1'b0;
    csr_addr_i   = 6'd0;
    csr_wdata_i  = 13'd0;
    bypass_i     = 1'b0;
    vaddr_i      = 15'd0;
    access_i     = AK_READ;
    supervisor_i = 1'b0;
    rom_en_i     = 1'b0;
    rom_base_i   = 6'd0;
    rom_end_i    = 6'd0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    #1;

    // ---- Reset: every entry is unmapped ----------------------------------
    check("reset_p0_read", 15'h0000, AK_READ, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);
    check("reset_p31_fetch", 15'h7C00, AK_FETCH, 1'b1,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);

    // ---- Page 0: fully mapped, user; vaddr 0 is translated normally ------
    write_page(0, 9'h005, 1'b1, 1'b1, 1'b1, 1'b0);
    check("p0_read_va0", 15'h0000, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h1400, 24'h001400);
    check("p0_write_off3ff", 15'h03FF, AK_WRITE, 1'b0,
          1'b0, FC_NONE, 15'h17FF, 24'h0017FF);
    check("p0_fetch_0123", 15'h0123, AK_FETCH, 1'b0,
          1'b0, FC_NONE, 15'h1523, 24'h001523);
    check("p0_reserved_kind_fault", 15'h0000, 2'b11, 1'b0,
          1'b1, FC_BAD_ACCESS, 15'd0, 24'd0);
    check("p0_reserved_sup_fault", 15'h0000, 2'b11, 1'b1,
          1'b1, FC_BAD_ACCESS, 15'd0, 24'd0);

    // ---- Page 1: write-protected -----------------------------------------
    write_page(1, 9'h00A, 1'b1, 1'b0, 1'b1, 1'b0);
    check("p1_read", 15'h0400, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h2800, 24'h002800);
    check("p1_write_fault", 15'h0401, AK_WRITE, 1'b0,
          1'b1, FC_WRITE, 15'd0, 24'd0);
    check("p1_fetch", 15'h0400, AK_FETCH, 1'b0,
          1'b0, FC_NONE, 15'h2800, 24'h002800);

    // ---- Page 2: execute-never -------------------------------------------
    write_page(2, 9'h010, 1'b1, 1'b1, 1'b0, 1'b0);
    check("p2_fetch_fault", 15'h0800, AK_FETCH, 1'b0,
          1'b1, FC_EXEC, 15'd0, 24'd0);
    check("p2_read", 15'h0800, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h4000, 24'h004000);
    check("p2_write", 15'h0800, AK_WRITE, 1'b0,
          1'b0, FC_NONE, 15'h4000, 24'h004000);

    // ---- Page 3: supervisor-only; supervisor bypasses r/w/x --------------
    write_page(3, 9'h020, 1'b1, 1'b0, 1'b1, 1'b1);
    check("p3_user_read_fault", 15'h0C00, AK_READ, 1'b0,
          1'b1, FC_SUPERVISOR, 15'd0, 24'd0);
    check("p3_user_write_fault", 15'h0C00, AK_WRITE, 1'b0,
          1'b1, FC_SUPERVISOR, 15'd0, 24'd0);
    check("p3_user_fetch_fault", 15'h0C00, AK_FETCH, 1'b0,
          1'b1, FC_SUPERVISOR, 15'd0, 24'd0);
    check("p3_sup_read", 15'h0C00, AK_READ, 1'b1,
          1'b0, FC_NONE, 15'h0000, 24'h008000);
    check("p3_sup_write_bypass", 15'h0C00, AK_WRITE, 1'b1,
          1'b0, FC_NONE, 15'h0000, 24'h008000);
    check("p3_sup_fetch", 15'h0C00, AK_FETCH, 1'b1,
          1'b0, FC_NONE, 15'h0000, 24'h008000);

    // ---- Page 4: remains unmapped; supervisor still faults ---------------
    check("p4_user_read", 15'h1000, AK_READ, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);
    check("p4_sup_fetch", 15'h1000, AK_FETCH, 1'b1,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);
    check("p4_user_write", 15'h1000, AK_WRITE, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);

    // ---- Wide PPN: 24-bit system address, 15-bit paddr truncation --------
    write_page(6, 9'h1FF, 1'b1, 1'b1, 1'b1, 1'b0);
    check("p6_wide_sys", 15'h182A, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h7C2A, 24'h07FC2A);

    // ---- Read-protect ----------------------------------------------------
    write_page(8, 9'h021, 1'b0, 1'b1, 1'b1, 1'b0);
    check("p8_read_fault", 15'h2000, AK_READ, 1'b0,
          1'b1, FC_READ, 15'd0, 24'd0);
    check("p8_write", 15'h2000, AK_WRITE, 1'b0,
          1'b0, FC_NONE, 15'h0400, 24'h008400);
    check("p8_fetch", 15'h2000, AK_FETCH, 1'b0,
          1'b0, FC_NONE, 15'h0400, 24'h008400);

    // ---- ROM write window [5,5] ------------------------------------------
    write_page(5, 9'h030, 1'b1, 1'b1, 1'b1, 1'b0);
    rom_en_i   = 1'b1;
    rom_base_i = 6'd5;
    rom_end_i  = 6'd5;
    #1;
    check("rom_read", 15'h1400, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h4000, 24'h00C000);
    check("rom_write_fault", 15'h1400, AK_WRITE, 1'b0,
          1'b1, FC_ROM_WRITE, 15'd0, 24'd0);
    check("rom_sup_write_fault", 15'h1400, AK_WRITE, 1'b1,
          1'b1, FC_ROM_WRITE, 15'd0, 24'd0);

    write_page(7, 9'h031, 1'b1, 1'b1, 1'b1, 1'b0);
    check("non_rom_write", 15'h1C00, AK_WRITE, 1'b0,
          1'b0, FC_NONE, 15'h4400, 24'h00C400);

    rom_en_i = 1'b0;
    #1;
    check("rom_disabled_write", 15'h1400, AK_WRITE, 1'b0,
          1'b0, FC_NONE, 15'h4000, 24'h00C000);

    // ---- Bring-up bypass: identity map, including vaddr 0 ----------------
    bypass_i = 1'b1;
    #1;
    check("bypass_va0", 15'h0000, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h0000, 24'h000000);
    check("bypass_1234", 15'h1234, AK_READ, 1'b0,
          1'b0, FC_NONE, 15'h1234, 24'h001234);
    check("bypass_unmapped_p4", 15'h1000, AK_WRITE, 1'b0,
          1'b0, FC_NONE, 15'h1000, 24'h001000);
    check("bypass_fetch_2345", 15'h2345, AK_FETCH, 1'b0,
          1'b0, FC_NONE, 15'h2345, 24'h002345);
    check("bypass_reserved_kind", 15'h3000, 2'b11, 1'b0,
          1'b0, FC_NONE, 15'h3000, 24'h003000);
    bypass_i = 1'b0;
    #1;
    check("bypass_off_p4", 15'h1000, AK_READ, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);

    // ---- CSR clear of one entry ------------------------------------------
    write_page(0, 9'h005, 1'b0, 1'b0, 1'b0, 1'b0);
    check("csr_clear_p0", 15'h0000, AK_READ, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);

    // ---- Upper CSR entries are reserved, not aliases of 0..31 ------------
    write_page(63, 9'h1AA, 1'b1, 1'b1, 1'b1, 1'b0);
    check("reserved_entry_no_alias", 15'h7C00, AK_READ, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);

    // ---- Soft clear removes all mappings ---------------------------------
    @(negedge clk);
    clear_i = 1'b1;
    @(posedge clk);
    #1;
    clear_i = 1'b0;
    check("soft_clear_p5", 15'h1400, AK_READ, 1'b0,
          1'b1, FC_UNMAPPED, 15'd0, 24'd0);

    if (errors == 0)
      $display("TB_BESM6_MMU PASS checks=%0d", checks);
    else
      $display("TB_BESM6_MMU FAIL errors=%0d checks=%0d", errors, checks);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MMU_SV
