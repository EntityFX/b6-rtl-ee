  // ---------------------------------------------------------------------
  // Physical memory profile.
  // ---------------------------------------------------------------------
  logic [47:0] ext_dq_o;
  logic        ext_dq_oe;
  logic [47:0] ext_dq_i;

  generate
    if (MEM_PROFILE < 2) begin : g_bsram
      logic                    mem_req;
      logic                    mem_write;
      logic [PHYS_ADDR_W-1:0]  mem_addr;
      logic [47:0]             mem_wdata;
      logic                    mem_ready;
      logic [47:0]             mem_rdata;
      logic                    mem_error;

      besm6_mem_debug_mux #(
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem_mux (
        .clk          (clk_soc),
        .rst          (rst_mem),
        .cpu_req_i    (sram_req),
        .cpu_write_i  (sram_write),
        .cpu_addr_i   (sram_addr),
        .cpu_wdata_i  (sram_wdata),
        .cpu_ready_o  (sram_ready),
        .cpu_rdata_o  (sram_rdata),
        .cpu_error_o  (sram_error),
        .dbg_req_i    (dbg_mem_req),
        .dbg_addr_i   (dbg_mem_addr[PHYS_ADDR_W-1:0]),
        .dbg_ack_o    (dbg_mem_ack),
        .dbg_rdata_o  (dbg_mem_rdata),
        .mem_req_o    (mem_req),
        .mem_write_o  (mem_write),
        .mem_addr_o   (mem_addr),
        .mem_wdata_o  (mem_wdata),
        .mem_ready_i  (mem_ready),
        .mem_rdata_i  (mem_rdata),
        .mem_error_i  (mem_error)
      );

      besm6_mem_bsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(mem_req),
        .write_i(mem_write),
        .addr_i(mem_addr),
        .wdata_i(mem_wdata),
        .ready_o(mem_ready),
        .rdata_o(mem_rdata),
        .error_o(mem_error)
      );

      assign ddr3_a       = 15'd0;
      assign ddr3_ba      = 3'd0;
      assign ddr3_cas_n   = 1'b1;
      assign ddr3_cke     = 1'b0;
      assign ddr3_ck_p    = 1'b0;
      assign ddr3_ck_n    = 1'b1;
      assign ddr3_cs_n    = 1'b1;
      assign ddr3_ras_n   = 1'b1;
      assign ddr3_reset_n = 1'b0;
      assign ddr3_we_n    = 1'b1;
      assign ddr3_odt     = 1'b0;
      assign ddr3_dm      = 4'b0000;
      assign ddr3_dq      = 32'bz;
      assign ddr3_dqs_p   = 4'bz;
      assign ddr3_dqs_n   = 4'bz;

      assign ext_sram_addr_o = 17'd0;
      assign ext_sram_dq_io  = 48'bz;
      assign ext_sram_be_n_o = 6'h3F;
      assign ext_sram_cs_n_o = 1'b1;
      assign ext_sram_oe_n_o = 1'b1;
      assign ext_sram_we_n_o = 1'b1;
    end
`ifdef BESM6_MEM_SIM128K
    // Simulation-only 128K backend for OS Dubna.  Select it by compiling the
    // board top with -DBESM6_MEM_SIM128K; it is never part of a synthesis
    // filelist (besm6_mem_sim128k itself fails closed under SYNTHESIS).
    else if (MEM_PROFILE >= 2) begin : g_sim128k
      besm6_mem_sim128k #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(sram_req),
        .write_i(sram_write),
        .addr_i(sram_addr),
        .wdata_i(sram_wdata),
        .be_i(sram_be),
        .ready_o(sram_ready),
        .rdata_o(sram_rdata),
        .error_o(sram_error)
      );

      assign ddr3_a       = 14'd0;
      assign ddr3_ba      = 3'd0;
      assign ddr3_cas_n   = 1'b1;
      assign ddr3_cke     = 1'b0;
      assign ddr3_ck_p    = 1'b0;
      assign ddr3_ck_n    = 1'b1;
      assign ddr3_cs_n    = 1'b1;
      assign ddr3_ras_n   = 1'b1;
      assign ddr3_reset_n = 1'b0;
      assign ddr3_we_n    = 1'b1;
      assign ddr3_odt     = 1'b0;
      assign ddr3_dm      = 2'b00;
      assign ddr3_dq      = 16'bz;
      assign ddr3_dqs_p   = 2'bz;
      assign ddr3_dqs_n   = 2'bz;

      assign ext_sram_addr_o = 17'd0;
      assign ext_sram_dq_io  = 48'bz;
      assign ext_sram_be_n_o = 6'h3F;
      assign ext_sram_cs_n_o = 1'b1;
      assign ext_sram_oe_n_o = 1'b1;
      assign ext_sram_we_n_o = 1'b1;

      assign dbg_mem_ack   = dbg_mem_req;
      assign dbg_mem_rdata = 48'd0;
    end
`endif
    else if (MEM_128K_BACKEND == 0) begin : g_ddr3
      besm6_mem_ddr3 #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(sram_req),
        .write_i(sram_write),
        .addr_i(sram_addr),
        .wdata_i(sram_wdata),
        .ready_o(sram_ready),
        .rdata_o(sram_rdata),
        .error_o(sram_error),
        .ddr3_a(ddr3_a),
        .ddr3_ba(ddr3_ba),
        .ddr3_cas_n(ddr3_cas_n),
        .ddr3_cke(ddr3_cke),
        .ddr3_ck_p(ddr3_ck_p),
        .ddr3_ck_n(ddr3_ck_n),
        .ddr3_cs_n(ddr3_cs_n),
        .ddr3_ras_n(ddr3_ras_n),
        .ddr3_reset_n(ddr3_reset_n),
        .ddr3_we_n(ddr3_we_n),
        .ddr3_odt(ddr3_odt),
        .ddr3_dq(ddr3_dq),
        .ddr3_dqs_p(ddr3_dqs_p),
        .ddr3_dqs_n(ddr3_dqs_n),
        .ddr3_dm(ddr3_dm)
      );

      assign ext_sram_addr_o = 17'd0;
      assign ext_sram_dq_io  = 48'bz;
      assign ext_sram_be_n_o = 6'h3F;
      assign ext_sram_cs_n_o = 1'b1;
      assign ext_sram_oe_n_o = 1'b1;
      assign ext_sram_we_n_o = 1'b1;
      // The debug word window is only offered by the on-chip BSRAM profiles;
      // external backends acknowledge immediately with zero and are
      // documented as not observable.
      assign dbg_mem_ack   = dbg_mem_req;
      assign dbg_mem_rdata = 48'd0;
    end else begin : g_extsram
      besm6_mem_extsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(sram_req),
        .write_i(sram_write),
        .addr_i(sram_addr),
        .wdata_i(sram_wdata),
        .ready_o(sram_ready),
        .rdata_o(sram_rdata),
        .error_o(sram_error),
        .sram_addr_o(ext_sram_addr_o),
        .sram_dq_o(ext_dq_o),
        .sram_dq_i(ext_dq_i),
        .sram_dq_oe_o(ext_dq_oe),
        .sram_be_n_o(ext_sram_be_n_o),
        .sram_cs_n_o(ext_sram_cs_n_o),
        .sram_oe_n_o(ext_sram_oe_n_o),
        .sram_we_n_o(ext_sram_we_n_o)
      );
      assign ext_dq_i       = ext_sram_dq_io;
      assign ext_sram_dq_io = ext_dq_oe ? ext_dq_o : 48'bz;

      assign ddr3_a       = 15'd0;
      assign ddr3_ba      = 3'd0;
      assign ddr3_cas_n   = 1'b1;
      assign ddr3_cke     = 1'b0;
      assign ddr3_ck_p    = 1'b0;
      assign ddr3_ck_n    = 1'b1;
      assign ddr3_cs_n    = 1'b1;
      assign ddr3_ras_n   = 1'b1;
      assign ddr3_reset_n = 1'b0;
      assign ddr3_we_n    = 1'b1;
      assign ddr3_odt     = 1'b0;
      assign ddr3_dm      = 4'b0000;
      assign ddr3_dq      = 32'bz;
      assign ddr3_dqs_p   = 4'bz;
      assign ddr3_dqs_n   = 4'bz;
      assign dbg_mem_ack   = dbg_mem_req;
      assign dbg_mem_rdata = 48'd0;
    end
  endgenerate

