// tb_besm6_zynq_smoke -- static smoke simulation for the Zynq-7020 profile.
//
// This is a functional check of the PL top plus a PS-side AXI-Lite stand-in:
//   1. release reset, disable the internal cold-boot ROM (direct entry);
//   2. use the PS main-memory window to preload hello.mem at word 0x200;
//   3. set BOOT_K=0o1000, pulse BOOT_LOAD;
//   4. wait for HALT, collect the *64 character stream (2D 42 FE) and check
//      K=0o1001/H=1, retired=2, A=0;
//   5. exercise the PS media window (write/read one 48-bit word through
//      m_axi_media and the AXI-Lite media stub);
//   6. exercise the volume catalog and paged-MMU CSR shadow readback.
//
// It is not a hardware boot, not a Vivado/Petalinux flow and not a timing or
// bitstream claim.
`ifndef TB_BESM6_ZYNQ_SMOKE_SV
`define TB_BESM6_ZYNQ_SMOKE_SV

module tb_besm6_zynq_smoke;
  localparam int unsigned AXI_ADDR_W = 12;
  localparam int unsigned AXI_DATA_W = 64;

  // Profile selection mirrors the build switches (run_smoke.ps1).
`ifdef BESM6_SMOKE_128K
  localparam int  DUT_WORDS  = 131072;
  localparam int  DUT_ADDR_W = 17;
  localparam bit  DUT_EXT    = 1'b1;
`elsif BESM6_SMOKE_64K
  localparam int  DUT_WORDS  = 65536;
  localparam int  DUT_ADDR_W = 16;
  localparam bit  DUT_EXT    = 1'b0;
`else
  localparam int  DUT_WORDS  = 32768;
  localparam int  DUT_ADDR_W = 15;
  localparam bit  DUT_EXT    = 1'b0;
`endif
`ifdef BESM6_SMOKE_PAGED
  localparam bit  DUT_PAGED  = 1'b1;
`else
  localparam bit  DUT_PAGED  = 1'b0;
`endif
  localparam int  PPN_W = (DUT_ADDR_W == 17) ? 7 :
                          (DUT_ADDR_W == 16) ? 6 : 5;

  // hello.mem, word addresses 0x200..0x204.
  logic [47:0] hello [0:4];
  initial begin
    hello[0] = 48'h034202000000;
    hello[1] = 48'h0D8000000000;
    hello[2] = 48'h000204000000;
    hello[3] = 48'h000000800000;
    hello[4] = 48'h2D427A000000;
  end

  // Control register offsets (keep in sync with besm6_zynq_axil_ctrl.sv).
  localparam logic [11:0] R_SYS_CTRL      = 12'h000;
  localparam logic [11:0] R_SYS_STATUS    = 12'h008;
  localparam logic [11:0] R_RETIRED       = 12'h020;
  localparam logic [11:0] R_CPU_KH        = 12'h028;
  localparam logic [11:0] R_CPU_A         = 12'h030;
  localparam logic [11:0] R_BOOT_K        = 12'h038;
  localparam logic [11:0] R_BOOT_H        = 12'h040;
  localparam logic [11:0] R_BOOT_LOAD     = 12'h048;
  localparam logic [11:0] R_CHAR_DATA     = 12'h050;
  localparam logic [11:0] R_CHAR_STATUS   = 12'h058;
  localparam logic [11:0] R_MEDIA_ADDR    = 12'h0C0;
  localparam logic [11:0] R_MEDIA_DATA    = 12'h0C8;
  localparam logic [11:0] R_MEM_ADDR      = 12'h0D8;
  localparam logic [11:0] R_MEM_DATA      = 12'h0E0;
  localparam logic [11:0] R_MMU_CTRL      = 12'h0A0;
  localparam logic [11:0] R_PAGED_CTRL    = 12'h140;
  localparam logic [11:0] R_PTE_ADDR      = 12'h148;
  localparam logic [11:0] R_PTE_DATA      = 12'h150;
  localparam logic [11:0] R_PTE_APPLY     = 12'h158;
  localparam logic [11:0] R_SWAP_STATUS   = 12'h198;
  localparam logic [11:0] R_VOL_ID_LO     = 12'h200;
  localparam logic [11:0] R_VOL_ID_HI     = 12'h208;
  localparam logic [11:0] R_VOL_FLAGS     = 12'h210;
  localparam logic [11:0] R_VOL_ZONES     = 12'h218;

  logic clk = 1'b0;
  logic pl_resetn = 1'b0;
  always #5 clk = ~clk;

  // AXI-Lite control master (PS model).
  logic [AXI_ADDR_W-1:0] s_axi_awaddr;
  logic                  s_axi_awvalid;
  logic                  s_axi_awready;
  logic [AXI_DATA_W-1:0] s_axi_wdata;
  logic [7:0]            s_axi_wstrb;
  logic                  s_axi_wvalid;
  logic                  s_axi_wready;
  logic [1:0]            s_axi_bresp;
  logic                  s_axi_bvalid;
  logic                  s_axi_bready;
  logic [AXI_ADDR_W-1:0] s_axi_araddr;
  logic                  s_axi_arvalid;
  logic                  s_axi_arready;
  logic [AXI_DATA_W-1:0] s_axi_rdata;
  logic [1:0]            s_axi_rresp;
  logic                  s_axi_rvalid;
  logic                  s_axi_rready;

  // AXI-Lite media master (PL) to stub slave (PS).
  logic [31:0]           m_awaddr;
  logic                  m_awvalid;
  logic                  m_awready;
  logic [AXI_DATA_W-1:0] m_wdata;
  logic [7:0]            m_wstrb;
  logic                  m_wvalid;
  logic                  m_wready;
  logic [1:0]            m_bresp;
  logic                  m_bvalid;
  logic                  m_bready;
  logic [31:0]           m_araddr;
  logic                  m_arvalid;
  logic                  m_arready;
  logic [AXI_DATA_W-1:0] m_rdata;
  logic [1:0]            m_rresp;
  logic                  m_rvalid;
  logic                  m_rready;

  logic                  uart_tx;
  logic                  uart_rx = 1'b1;
  logic                  pl_irq;

  logic                  ext_ce_n, ext_we_n, ext_oe_n;
  logic                  ext_dq_oe;
  logic [5:0]            ext_be_n;
  logic [DUT_ADDR_W-1:0] ext_addr;
  logic [47:0]           ext_wdata;
  logic [47:0]           ext_rdata;

  // Reserved paged-MMU seam (not exercised by the direct 32K profile).
  logic                  pg_enable, pg_assign, pg_prot;
  logic                  pg_pte_we, pg_rp_we, pg_rz_we;
  logic [4:0]            pg_pte_index;
  logic [15:0]           pg_pte_wdata;
  logic [2:0]            pg_rp_group;
  logic [47:0]           pg_rp_wdata;
  logic [1:0]            pg_rz_group;
  logic [47:0]           pg_rz_wdata;
  logic [15:0]           pg_pte_rdata;
  logic                  pg_page_fault;
  logic [2:0]            pg_fault_cause;
  logic [14:0]           pg_fault_addr;
  logic                  pg_dirty;

  int errors = 0;
  int chars [0:15];
  int nchars = 0;
  logic [63:0] rd;

  // ---------------------------------------------------------------------
  // DUT.
  // ---------------------------------------------------------------------
  besm6_zynq_top #(
    .MEM_WORDS(DUT_WORDS),
    .PHYS_ADDR_W(DUT_ADDR_W),
    .EXTERNAL_SRAM(DUT_EXT),
    .PAGED_MMU(DUT_PAGED)
  ) dut (
    .pl_clk(clk),
    .pl_resetn(pl_resetn),
    .uart_tx(uart_tx),
    .uart_rx(uart_rx),

    .s_axi_awaddr(s_axi_awaddr),
    .s_axi_awvalid(s_axi_awvalid),
    .s_axi_awready(s_axi_awready),
    .s_axi_wdata(s_axi_wdata),
    .s_axi_wstrb(s_axi_wstrb),
    .s_axi_wvalid(s_axi_wvalid),
    .s_axi_wready(s_axi_wready),
    .s_axi_bresp(s_axi_bresp),
    .s_axi_bvalid(s_axi_bvalid),
    .s_axi_bready(s_axi_bready),
    .s_axi_araddr(s_axi_araddr),
    .s_axi_arvalid(s_axi_arvalid),
    .s_axi_arready(s_axi_arready),
    .s_axi_rdata(s_axi_rdata),
    .s_axi_rresp(s_axi_rresp),
    .s_axi_rvalid(s_axi_rvalid),
    .s_axi_rready(s_axi_rready),

    .m_axi_media_awaddr(m_awaddr),
    .m_axi_media_awvalid(m_awvalid),
    .m_axi_media_awready(m_awready),
    .m_axi_media_wdata(m_wdata),
    .m_axi_media_wstrb(m_wstrb),
    .m_axi_media_wvalid(m_wvalid),
    .m_axi_media_wready(m_wready),
    .m_axi_media_bresp(m_bresp),
    .m_axi_media_bvalid(m_bvalid),
    .m_axi_media_bready(m_bready),
    .m_axi_media_araddr(m_araddr),
    .m_axi_media_arvalid(m_arvalid),
    .m_axi_media_arready(m_arready),
    .m_axi_media_rdata(m_rdata),
    .m_axi_media_rresp(m_rresp),
    .m_axi_media_rvalid(m_rvalid),
    .m_axi_media_rready(m_rready),

    .ext_sram_addr(ext_addr),
    .ext_sram_dq_o(ext_wdata),
    .ext_sram_dq_i(ext_rdata),
    .ext_sram_dq_oe(ext_dq_oe),
    .ext_sram_be_n(ext_be_n),
    .ext_sram_cs_n(ext_ce_n),
    .ext_sram_oe_n(ext_oe_n),
    .ext_sram_we_n(ext_we_n),

    .paged_enable(pg_enable),
    .paged_assignment_blocked(pg_assign),
    .paged_protection_blocked(pg_prot),
    .paged_pte_we(pg_pte_we),
    .paged_pte_index(pg_pte_index),
    .paged_pte_wdata(pg_pte_wdata),
    .paged_pte_rdata(pg_pte_rdata),
    .paged_rp_we(pg_rp_we),
    .paged_rp_group(pg_rp_group),
    .paged_rp_wdata(pg_rp_wdata),
    .paged_rz_we(pg_rz_we),
    .paged_rz_group(pg_rz_group),
    .paged_rz_wdata(pg_rz_wdata),
    .paged_page_fault(pg_page_fault),
    .paged_fault_cause(pg_fault_cause),
    .paged_fault_addr(pg_fault_addr),
    .paged_dirty(pg_dirty),

    .pl_irq(pl_irq)
  );

  // PS-side media stub.
  besm6_zynq_media_stub #(
    .AXI_ADDR_W(32),
    .AXI_DATA_W(64),
    .WORDS(65536)
  ) u_media_stub (
    .clk(clk),
    .rst(~pl_resetn),
    .s_axi_awaddr(m_awaddr),
    .s_axi_awvalid(m_awvalid),
    .s_axi_awready(m_awready),
    .s_axi_wdata(m_wdata),
    .s_axi_wstrb(m_wstrb),
    .s_axi_wvalid(m_wvalid),
    .s_axi_wready(m_wready),
    .s_axi_bresp(m_bresp),
    .s_axi_bvalid(m_bvalid),
    .s_axi_bready(m_bready),
    .s_axi_araddr(m_araddr),
    .s_axi_arvalid(m_arvalid),
    .s_axi_arready(m_arready),
    .s_axi_rdata(m_rdata),
    .s_axi_rresp(m_rresp),
    .s_axi_rvalid(m_rvalid),
    .s_axi_rready(m_rready)
  );

  // ---------------------------------------------------------------------
  // External SRAM model for the 128K profile.  Unused for 32K/64K BRAM.
  // ---------------------------------------------------------------------
  logic [47:0] ext_mem [0:DUT_WORDS-1];

  always_comb begin
    ext_rdata = DUT_EXT ? ext_mem[ext_addr] : 48'd0;
  end

  always_ff @(posedge clk) begin
    if (DUT_EXT && !ext_ce_n && !ext_we_n)
      ext_mem[ext_addr] <= ext_wdata;
  end

  // ---------------------------------------------------------------------
  // AXI-Lite master helpers.
  // ---------------------------------------------------------------------
  task automatic axil_write(input logic [11:0] addr, input logic [63:0] data);
    logic aw_ok, w_ok;
    aw_ok = 1'b0;
    w_ok  = 1'b0;
    @(negedge clk);
    s_axi_awaddr  = addr;
    s_axi_awvalid = 1'b1;
    s_axi_wdata   = data;
    s_axi_wstrb   = 8'hFF;
    s_axi_wvalid  = 1'b1;
    s_axi_bready  = 1'b1;
    while (!(aw_ok && w_ok)) begin
      @(posedge clk);
      if (s_axi_awvalid && s_axi_awready) aw_ok = 1'b1;
      if (s_axi_wvalid  && s_axi_wready)  w_ok  = 1'b1;
      @(negedge clk);
      if (aw_ok) s_axi_awvalid = 1'b0;
      if (w_ok)  s_axi_wvalid  = 1'b0;
    end
    while (!s_axi_bvalid) @(posedge clk);
    @(negedge clk);
    s_axi_bready = 1'b0;
  endtask

  task automatic axil_read(input logic [11:0] addr, output logic [63:0] data);
    @(negedge clk);
    s_axi_araddr  = addr;
    s_axi_arvalid = 1'b1;
    s_axi_rready  = 1'b1;
    while (!(s_axi_arvalid && s_axi_arready)) @(posedge clk);
    @(negedge clk);
    s_axi_arvalid = 1'b0;
    while (!s_axi_rvalid) @(posedge clk);
    data = s_axi_rdata;
    @(negedge clk);
    s_axi_rready = 1'b0;
  endtask

  task automatic check(input bit cond, input string what);
    if (!cond) begin
      $display("ZYNQ_SMOKE FAIL: %s", what);
      errors = errors + 1;
    end
  endtask

  // ---------------------------------------------------------------------
  // Sequence.
  // ---------------------------------------------------------------------
  initial begin
    s_axi_awaddr  = '0;
    s_axi_awvalid = 1'b0;
    s_axi_wdata   = '0;
    s_axi_wstrb   = '0;
    s_axi_wvalid  = 1'b0;
    s_axi_bready  = 1'b0;
    s_axi_araddr  = '0;
    s_axi_arvalid = 1'b0;
    s_axi_rready  = 1'b0;

    repeat (5) @(posedge clk);
    pl_resetn = 1'b1;
    repeat (5) @(posedge clk);

    // 1. Direct entry: disable the cold-boot ROM sequencer.
    axil_write(R_SYS_CTRL, 64'h0);

    // 2. Preload hello.mem through the PS main-memory window.
    for (int i = 0; i < 5; i++) begin
      axil_write(R_MEM_ADDR, 64'h200 + i);
      axil_write(R_MEM_DATA, {16'd0, hello[i]});
    end

    // 3. Boot at K=0o1000/H=0.
    axil_write(R_BOOT_K, 64'(15'o1000));
    axil_write(R_BOOT_H, 64'h0);
    axil_write(R_BOOT_LOAD, 64'h1);

    // 4. Wait for HALT (SYS_STATUS bit 2) with a bounded timeout.
    begin
      int guard;
      guard = 0;
      rd = 64'd0;
      while (!rd[2] && guard < 4000) begin
        repeat (10) @(posedge clk);
        axil_read(R_SYS_STATUS, rd);
        guard = guard + 1;
      end
      check(rd[2], "CPU did not reach HALT");
    end

    // 5. Collect characters.
    begin
      logic [63:0] st;
      logic [63:0] ch;
      int guard;
      guard = 0;
      nchars = 0;
      axil_read(R_CHAR_STATUS, st);
      while (!st[5] && guard < 64) begin
        axil_read(R_CHAR_DATA, ch);
        chars[nchars] = ch[7:0];
        nchars = nchars + 1;
        axil_read(R_CHAR_STATUS, st);
        guard = guard + 1;
      end
    end
    check(nchars == 3, "hello character count");
    check((nchars > 0) && (chars[0] == 8'h2D), "hello char0 = 2D");
    check((nchars > 1) && (chars[1] == 8'h42), "hello char1 = 42");
    check((nchars > 2) && (chars[2] == 8'hFE), "hello char2 = FE");

    // 6. Architectural state.
    axil_read(R_RETIRED, rd);
    check(rd == 64'd2, "retired == 2");
    axil_read(R_CPU_KH, rd);
    check(rd[14:0] == 15'o1001, "K == 0o1001");
    check(rd[15] == 1'b1, "H == 1");
    axil_read(R_CPU_A, rd);
    check(rd[47:0] == 48'd0, "A == 0");

    // 7. Media window: one 48-bit word round-trip through m_axi_media.
    axil_write(R_MEDIA_ADDR, 64'h10);
    axil_write(R_MEDIA_DATA, 64'h0000_A5A5_0123_4567);
    axil_write(R_MEDIA_ADDR, 64'h10);
    axil_read(R_MEDIA_DATA, rd);
    check(rd[47:0] == 48'hA5A5_0123_4567, "media window round-trip");

    // 8. Volume catalog and paged-MMU CSR shadow readback.
    axil_write(R_VOL_ID_LO, 64'h1122_3344);
    axil_write(R_VOL_ID_HI, 64'h0000_5566);
    axil_write(R_VOL_FLAGS, 64'h3);
    axil_write(R_VOL_ZONES, 64'd288);
    axil_read(R_VOL_ID_LO, rd);
    check(rd[31:0] == 32'h1122_3344, "volume id low");
    axil_read(R_VOL_ID_HI, rd);
    check(rd[15:0] == 16'h5566, "volume id high");
    axil_read(R_VOL_FLAGS, rd);
    check(rd[1:0] == 2'b11, "volume flags");
    axil_read(R_VOL_ZONES, rd);
    check(rd[13:0] == 14'd288, "volume zones");

    axil_write(R_PTE_ADDR, 64'h2);
    axil_write(R_PTE_DATA, 64'h0C05);   // present/mod + ppn 5 (PPN_W=5)
    axil_write(R_PTE_APPLY, 64'h1);
    axil_write(R_PTE_ADDR, 64'h2);
    axil_read(R_PTE_DATA, rd);
    check(rd[11:0] == 12'hC05, "PTE shadow/live readback round-trip");

    // 9. Paged translation integration (paged builds only).  Clear the CPU
    //    (which also clears the PTE table), reload hello at physical page 2
    //    (word 0x800), map virtual page 0 to ppn=2, enable paging, and boot
    //    again at virtual K=0o1000.  The fetch/output must be identical.
    if (DUT_PAGED) begin
      logic [63:0] st2, ch2;
      logic [63:0] pte_val;
      int n2, guard2;
      logic [63:0] pte_word;

      axil_write(R_SYS_CTRL, 64'h1);      // clear CPU + paged MMU tables
      axil_write(R_SYS_CTRL, 64'h0);
      // Virtual page 0 maps to physical page 2; the image's page offset is
      // 0x200, so the fetch lands at 0x800 + 0x200 = 0xA00.
      for (int i = 0; i < 5; i++) begin
        axil_write(R_MEM_ADDR, 64'hA00 + i);
        axil_write(R_MEM_DATA, {16'd0, hello[i]});
      end

      // PTE[0] = present,r,w,x + ppn 2.
      pte_word = (64'd1 << (PPN_W + 6)) |
                 (64'd1 << (PPN_W + 2)) |
                 (64'd1 << (PPN_W + 1)) |
                 (64'd1 << (PPN_W + 0)) | 64'd2;
      axil_write(R_PTE_ADDR, 64'h0);
      axil_write(R_PTE_DATA, pte_word);
      axil_write(R_PTE_APPLY, 64'h1);

      axil_write(R_MMU_CTRL, 64'h0);      // clear bypass
      axil_write(R_PAGED_CTRL, 64'h1);    // paging_enable=1

      axil_write(R_BOOT_K, 64'(15'o1000));
      axil_write(R_BOOT_H, 64'h0);
      axil_write(R_BOOT_LOAD, 64'h1);

      guard2 = 0;
      st2 = 64'd0;
      while (!st2[2] && guard2 < 4000) begin
        repeat (10) @(posedge clk);
        axil_read(R_SYS_STATUS, st2);
        guard2 = guard2 + 1;
      end
      check(st2[2], "paged CPU did not reach HALT");

      n2 = 0;
      guard2 = 0;
      axil_read(R_CHAR_STATUS, st2);
      while (!st2[5] && guard2 < 64) begin
        axil_read(R_CHAR_DATA, ch2);
        if (n2 < 16) chars[n2] = ch2[7:0];
        n2 = n2 + 1;
        axil_read(R_CHAR_STATUS, st2);
        guard2 = guard2 + 1;
      end
      check(n2 == 3, "paged hello character count");
      check((n2 > 0) && (chars[0] == 8'h2D), "paged char0 = 2D");
      check((n2 > 1) && (chars[1] == 8'h42), "paged char1 = 42");
      check((n2 > 2) && (chars[2] == 8'hFE), "paged char2 = FE");

      axil_read(R_RETIRED, rd);
      check(rd == 64'd2, "paged retired == 2");
      axil_read(R_CPU_KH, rd);
      check(rd[14:0] == 15'o1001, "paged K == 0o1001");
      check(rd[15] == 1'b1, "paged H == 1");
      axil_read(R_CPU_A, rd);
      check(rd[47:0] == 48'd0, "paged A == 0");

      // The live PTE must show present and referenced after the run.
      axil_write(R_PTE_ADDR, 64'h0);
      axil_read(R_PTE_DATA, pte_val);
      check(pte_val[PPN_W + 6] == 1'b1, "paged PTE present");
      check(pte_val[PPN_W + 4] == 1'b1, "paged PTE referenced");
    end

    axil_read(R_SWAP_STATUS, rd);
    check(rd[0] == 1'b0, "no spurious page fault");

    if (errors == 0) begin
      $display("ZYNQ_SMOKE PASS nchars=%0d", nchars);
      $display("ZYNQ_SMOKE chars=%02h %02h %02h",
               chars[0], chars[1], chars[2]);
    end else begin
      $display("ZYNQ_SMOKE FAIL errors=%0d", errors);
    end
    $finish;
  end

  initial begin
    #2000000;
    $display("ZYNQ_SMOKE TIMEOUT");
    $finish;
  end
endmodule

`endif  // TB_BESM6_ZYNQ_SMOKE_SV
