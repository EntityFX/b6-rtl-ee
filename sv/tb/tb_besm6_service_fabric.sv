// tb_besm6_service_fabric -- directed service-fabric test.
//
// Scenarios:
//   1. guest/supervisor MMIO write+read to timer and UART CSRs through the
//      *77 service ABI, the service dispatcher, besm6_guest_mmio and
//      besm6_periph_bridge; the read values are also verified through the
//      external sys_* CSR master after the guest program halts.
//   2. unmapped guest MMIO (0xFF0F00) traps instead of completing.
//   3. external DMA writes/reads SRAM through besm6_service_arbiter while the
//      hosted wrapper is idle; a held request completes exactly once.
//   4. cold boot with an external DMA request held from reset: the boot copy
//      stays exclusively owned during boot, and the DMA transaction completes
//      once after boot_done.
//   5. direct besm6_service_arbiter unit checks: wrapper priority over DMA,
//      no duplicate completion for a held request, and the age-based
//      starvation escape (DMA promoted after waiting during boot).
//
// The top and the arbiter share rst; every scenario starts from a fresh reset.
`ifndef TB_BESM6_SERVICE_FABRIC_SV
`define TB_BESM6_SERVICE_FABRIC_SV

module tb_besm6_service_fabric;
  localparam logic [23:0] TIM_COMPARE = 24'hFF0301;
  localparam logic [23:0] UART_BAUD   = 24'hFF0400;
  localparam logic [23:0] BAD_MMIO    = 24'hFF0F00;
  localparam logic [23:0] DMA_ADDR    = 24'h002500;

  localparam logic [23:0] H_STOP = 24'h0D8000;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  // DUT controls.
  logic        clear_i;
  logic        privileged_i;
  logic        boot_enable_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;
  logic        boot_done_o;
  logic        boot_error_o;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_overlay_en_o;
  logic        boot_ov_hit_o;
  logic [47:0] boot_ov_rdata_o;
  logic        service_boot_mode_o;

  logic        ext_req;
  logic        ext_write;
  logic [23:0] ext_addr;
  logic [47:0] ext_wdata;
  logic [5:0]  ext_be;
  logic [1:0]  ext_size;
  logic        ext_ready;
  logic [47:0] ext_rdata;
  logic        ext_error;
  logic [1:0]  ext_owner;
  logic        ext_busy;
  logic        ext_grant;

  logic        refresh_req_i;
  logic        refresh_ack_o;

  logic        sram_req_o;
  logic        sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i;

  logic        sys_req_i;
  logic        sys_write_i;
  logic [23:0] sys_addr_i;
  logic [47:0] sys_wdata_i;
  logic [5:0]  sys_be_i;
  logic [1:0]  sys_size_i;
  logic        sys_ready_o;
  logic [47:0] sys_rdata_o;
  logic        sys_error_o;

  logic        uart_tx_o;
  logic        uart_rx_i;

  logic        halt_o;
  logic        trap_o;
  logic        unsupported_o;
  logic [14:0] k_o;
  logic        h_o;
  logic [47:0] a_o;
  logic [47:0] y_o;
  logic [5:0]  r_o;
  logic [63:0] retired_o;

  logic        profile_hosted_o;
  logic [8:0]  xc_vector_o;
  logic        xc_service_o;
  logic        xc_vector_valid_o;

  // External media image model (unused, but the port must be attached).
  logic        media_config_we_i;
  logic [5:0]  media_unit_i;
  logic [47:0] media_tape_id_i;
  logic        media_present_i;
  logic        media_writable_i;
  logic        media_mem_rd_req_o;
  logic [20:0] media_mem_rd_addr_o;
  logic        media_mem_rd_ready_i;
  logic [47:0] media_mem_rd_rdata_i;
  logic        media_mem_rd_error_i;
  logic        media_mem_wr_req_o;
  logic [20:0] media_mem_wr_addr_o;
  logic [47:0] media_mem_wr_wdata_o;
  logic        media_mem_wr_ready_i;
  logic        media_mem_wr_error_i;

  logic        media_we_i;
  logic [1:0]  media_sel_i;
  logic [18:0] media_addr_i;
  logic [47:0] media_wdata_i;
  logic [47:0] media_rdata_i;

  // Direct arbiter unit instance.
  logic        arb_boot_active;
  logic        arb_m_boot_req, arb_m_boot_write;
  logic [23:0] arb_m_boot_addr;
  logic [47:0] arb_m_boot_wdata;
  logic [5:0]  arb_m_boot_be;
  logic [1:0]  arb_m_boot_size;
  logic        arb_m_boot_ready;
  logic [47:0] arb_m_boot_rdata;
  logic        arb_m_boot_error;

  logic        arb_m_wrap_req, arb_m_wrap_write;
  logic [23:0] arb_m_wrap_addr;
  logic [47:0] arb_m_wrap_wdata;
  logic [5:0]  arb_m_wrap_be;
  logic [1:0]  arb_m_wrap_size;
  logic        arb_m_wrap_ready;
  logic [47:0] arb_m_wrap_rdata;
  logic        arb_m_wrap_error;

  logic        arb_m_ext_req, arb_m_ext_write;
  logic [23:0] arb_m_ext_addr;
  logic [47:0] arb_m_ext_wdata;
  logic [5:0]  arb_m_ext_be;
  logic [1:0]  arb_m_ext_size;
  logic        arb_m_ext_ready;
  logic [47:0] arb_m_ext_rdata;
  logic        arb_m_ext_error;

  logic        arb_s_req, arb_s_write;
  logic [23:0] arb_s_addr;
  logic [47:0] arb_s_wdata;
  logic [5:0]  arb_s_be;
  logic [1:0]  arb_s_size;
  logic        arb_s_ready;
  logic [47:0] arb_s_rdata;
  logic        arb_s_error;

  logic [1:0]  arb_owner;
  logic [2:0]  arb_grant;
  logic        arb_busy;
  logic        arb_complete;
  logic [2:0]  arb_blocked;

  // ---------------------------------------------------------------------
  // SRAM and media model.
  // ---------------------------------------------------------------------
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

  // ---------------------------------------------------------------------
  // DUT.
  // ---------------------------------------------------------------------
  besm6_soc_complete_top dut (
    .clk(clk),
    .rst(rst),
    .rst_repl_i({4{rst}}),
    .clear_i(clear_i),
    .privileged_i(privileged_i),

    .boot_enable_i(boot_enable_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .boot_done_o(boot_done_o),
    .boot_error_o(boot_error_o),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_overlay_en_o(boot_overlay_en_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),
    .service_boot_mode_o(service_boot_mode_o),

    .ext_service_req(ext_req),
    .ext_service_write(ext_write),
    .ext_service_addr(ext_addr),
    .ext_service_wdata(ext_wdata),
    .ext_service_be(ext_be),
    .ext_service_size(ext_size),
    .ext_service_ready_o(ext_ready),
    .ext_service_rdata_o(ext_rdata),
    .ext_service_error_o(ext_error),
    .ext_service_owner_o(ext_owner),
    .ext_service_busy_o(ext_busy),
    .ext_service_grant_o(ext_grant),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),

    .sys_req_i(sys_req_i),
    .sys_write_i(sys_write_i),
    .sys_addr_i(sys_addr_i),
    .sys_wdata_i(sys_wdata_i),
    .sys_be_i(sys_be_i),
    .sys_size_i(sys_size_i),
    .sys_ready_o(sys_ready_o),
    .sys_rdata_o(sys_rdata_o),
    .sys_error_o(sys_error_o),

    .uart_tx_o(uart_tx_o),
    .uart_rx_i(uart_rx_i),

    .sup_profile_hosted_i(1'b1),
    .sup_service_present_i({80{1'b1}}),
    .profile_hosted_i(1'b1),
    .service_present_i({80{1'b1}}),

    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),
    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i),

    .xc_service_o(xc_service_o),
    .xc_vector_valid_o(xc_vector_valid_o),
    .xc_vector_o(xc_vector_o),

    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .retired_o(retired_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o)
  );

  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
    .rd_req_i(media_mem_rd_req_o),
    .rd_addr_i(media_mem_rd_addr_o),
    .rd_ready_o(media_mem_rd_ready_i),
    .rd_rdata_o(media_mem_rd_rdata_i),
    .rd_error_o(media_mem_rd_error_i),
    .wr_req_i(media_mem_wr_req_o),
    .wr_addr_i(media_mem_wr_addr_o),
    .wr_wdata_i(media_mem_wr_wdata_o),
    .wr_ready_o(media_mem_wr_ready_i),
    .wr_error_o(media_mem_wr_error_i),
    .media_we_i(media_we_i),
    .media_sel_i(media_sel_i),
    .media_drum_unit_i(media_unit_i),
    .media_addr_i(media_addr_i),
    .media_wdata_i(media_wdata_i),
    .media_rdata_o(media_rdata_i)
  );

  // ---------------------------------------------------------------------
  // Direct arbiter unit instance.  Slave completes in one cycle and returns
  // a fixed word so the testbench can check routing.
  // ---------------------------------------------------------------------
  besm6_service_arbiter #(.STARVE_LIMIT(4)) u_arb (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .boot_active_i(arb_boot_active),
    .m_boot_req_i(arb_m_boot_req),
    .m_boot_write_i(arb_m_boot_write),
    .m_boot_addr_i(arb_m_boot_addr),
    .m_boot_wdata_i(arb_m_boot_wdata),
    .m_boot_be_i(arb_m_boot_be),
    .m_boot_size_i(arb_m_boot_size),
    .m_boot_ready_o(arb_m_boot_ready),
    .m_boot_rdata_o(arb_m_boot_rdata),
    .m_boot_error_o(arb_m_boot_error),
    .m_wrap_req_i(arb_m_wrap_req),
    .m_wrap_write_i(arb_m_wrap_write),
    .m_wrap_addr_i(arb_m_wrap_addr),
    .m_wrap_wdata_i(arb_m_wrap_wdata),
    .m_wrap_be_i(arb_m_wrap_be),
    .m_wrap_size_i(arb_m_wrap_size),
    .m_wrap_ready_o(arb_m_wrap_ready),
    .m_wrap_rdata_o(arb_m_wrap_rdata),
    .m_wrap_error_o(arb_m_wrap_error),
    .m_ext_req_i(arb_m_ext_req),
    .m_ext_write_i(arb_m_ext_write),
    .m_ext_addr_i(arb_m_ext_addr),
    .m_ext_wdata_i(arb_m_ext_wdata),
    .m_ext_be_i(arb_m_ext_be),
    .m_ext_size_i(arb_m_ext_size),
    .m_ext_ready_o(arb_m_ext_ready),
    .m_ext_rdata_o(arb_m_ext_rdata),
    .m_ext_error_o(arb_m_ext_error),
    .s_req_o(arb_s_req),
    .s_write_o(arb_s_write),
    .s_addr_o(arb_s_addr),
    .s_wdata_o(arb_s_wdata),
    .s_be_o(arb_s_be),
    .s_size_o(arb_s_size),
    .s_ready_i(arb_s_ready),
    .s_rdata_i(arb_s_rdata),
    .s_error_i(arb_s_error),
    .owner_o(arb_owner),
    .grant_o(arb_grant),
    .busy_o(arb_busy),
    .complete_o(arb_complete),
    .blocked_o(arb_blocked)
  );

  assign arb_s_ready = arb_s_req;
  assign arb_s_rdata = 48'hB6B6_5A5A_1234;
  assign arb_s_error = 1'b0;

  // ---------------------------------------------------------------------
  // Helpers.
  // ---------------------------------------------------------------------
  integer errors;
  integer cases;
  integer cycles;
  integer boot_writes;
  integer ext_ready_total;
  integer ext_ready_boot;
  integer ext_grant_total;
  integer arb_ext_grants;
  integer arb_bad_grants;
  logic [1:0] ext_owner_q;
  logic   halt_seen_q;
  logic   trap_seen_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      boot_writes     <= 0;
      ext_ready_total <= 0;
      ext_ready_boot  <= 0;
      ext_grant_total <= 0;
      arb_ext_grants  <= 0;
      arb_bad_grants  <= 0;
      ext_owner_q     <= 2'd0;
      halt_seen_q     <= 1'b0;
      trap_seen_q     <= 1'b0;
    end else begin
      if (ext_grant)
        ext_grant_total <= ext_grant_total + 1;
      if (arb_grant == 3'b100)
        arb_ext_grants <= arb_ext_grants + 1;
      if ((arb_grant != 3'b000) && (arb_grant != 3'b001) &&
          (arb_grant != 3'b010) && (arb_grant != 3'b100))
        arb_bad_grants <= arb_bad_grants + 1;
      if (!boot_done_o && sram_req_o && sram_write_o && sram_ready_i)
        boot_writes <= boot_writes + 1;

      if (ext_ready) begin
        ext_ready_total <= ext_ready_total + 1;
        ext_owner_q     <= ext_owner;
        if (!boot_done_o)
          ext_ready_boot <= ext_ready_boot + 1;
      end

      if (halt_o)
        halt_seen_q <= 1'b1;
      if (trap_o)
        trap_seen_q <= 1'b1;
    end
  end

  always_ff @(posedge clk) begin
    if (!rst)
      cycles <= cycles + 1;
  end

  initial begin
    #800000;
    $display("SERVICE_FABRIC FAIL timeout cycles=%0d K=%0o H=%0d",
             cycles, k_o, h_o);
    $finish;
  end

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("SERVICE_FABRIC_FAIL %s cases=%0d cycles=%0d",
                 msg, cases, cycles);
      end
    end
  endtask

  task automatic mem_clear();
    integer i;
    begin
      for (i = 0; i < 32768; i = i + 1)
        mem[i] = 48'd0;
    end
  endtask

  task automatic setup_reset(
      input logic        boot_en,
      input logic [14:0] ext_k,
      input logic        ext_h,
      input logic        bypass);
    begin
      rst              = 1'b1;
      clear_i          = 1'b0;
      privileged_i     = 1'b0;
      boot_enable_i    = boot_en;
      boot_load_i      = 1'b1;
      boot_k_i         = ext_k;
      boot_h_i         = ext_h;
      ext_req          = 1'b0;
      ext_write        = 1'b0;
      ext_addr         = 24'd0;
      ext_wdata        = 48'd0;
      ext_be           = 6'h3F;
      ext_size         = 2'd0;
      refresh_req_i    = 1'b0;
      sys_req_i        = 1'b0;
      sys_write_i      = 1'b0;
      sys_addr_i       = 24'd0;
      sys_wdata_i      = 48'd0;
      sys_be_i         = 6'h3F;
      sys_size_i       = 2'd0;
      uart_rx_i        = 1'b1;
      media_config_we_i = 1'b0;
      media_unit_i     = 6'd24;
      media_tape_id_i  = 48'd0;
      media_present_i  = 1'b0;
      media_writable_i = 1'b1;
      media_we_i       = 1'b0;
      media_sel_i      = 2'd0;
      media_addr_i     = 19'd0;
      media_wdata_i    = 48'd0;

      arb_boot_active  = 1'b0;
      arb_m_boot_req   = 1'b0;
      arb_m_wrap_req   = 1'b0;
      arb_m_ext_req    = 1'b0;
      arb_m_boot_write = 1'b1;
      arb_m_wrap_write = 1'b0;
      arb_m_ext_write  = 1'b0;
      arb_m_boot_addr  = 24'h000080;
      arb_m_wrap_addr  = 24'h000100;
      arb_m_ext_addr   = 24'h000200;
      arb_m_boot_wdata = 48'h1111;
      arb_m_wrap_wdata = 48'h2222;
      arb_m_ext_wdata  = 48'h3333;
      arb_m_boot_be    = 6'h3F;
      arb_m_wrap_be    = 6'h3F;
      arb_m_ext_be     = 6'h3F;
      arb_m_boot_size  = 2'd0;
      arb_m_wrap_size  = 2'd0;
      arb_m_ext_size   = 2'd0;

      repeat (4) @(posedge clk);
    end
  endtask

  task automatic release_reset();
    begin
      @(negedge clk);
      #1;
      rst = 1'b0;
      @(posedge clk);
      #1;
    end
  endtask

  task automatic release_external_boot();
    begin
      @(negedge clk);
      boot_load_i = 1'b0;
    end
  endtask

  task automatic sys_bus(
      input  logic        wr,
      input  logic [23:0] a,
      input  logic [47:0] wd,
      output logic [47:0] rd,
      output logic        err);
    integer guard;
    begin
      @(negedge clk);
      sys_req_i   = 1'b1;
      sys_write_i = wr;
      sys_addr_i  = a;
      sys_wdata_i = wd;
      sys_be_i    = 6'h3F;
      sys_size_i  = 2'd0;
      guard = 0;
      @(posedge clk);
      #1;
      while (!sys_ready_o && guard < 200) begin
        @(posedge clk);
        #1;
        guard = guard + 1;
      end
      rd  = sys_rdata_o;
      err = sys_error_o;
      @(negedge clk);
      sys_req_i = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic ext_bus(
      input  logic        wr,
      input  logic [23:0] a,
      input  logic [47:0] wd,
      output logic [47:0] rd,
      output logic        err,
      output integer      pulses,
      output logic [1:0]  owner_at_ready);
    integer guard;
    begin
      pulses = 0;
      owner_at_ready = 2'd0;
      @(negedge clk);
      ext_req   = 1'b1;
      ext_write = wr;
      ext_addr  = a;
      ext_wdata = wd;
      ext_be    = 6'h3F;
      ext_size  = 2'd0;
      guard = 0;
      @(posedge clk);
      #1;
      while (!ext_ready && guard < 4000) begin
        @(posedge clk);
        #1;
        guard = guard + 1;
      end
      rd  = ext_rdata;
      err = ext_error;
      owner_at_ready = ext_owner;
      if (ext_ready)
        pulses = pulses + 1;
      // Hold req after completion; there must be no second completion.
      repeat (4) begin
        @(posedge clk);
        #1;
        if (ext_ready)
          pulses = pulses + 1;
      end
      @(negedge clk);
      ext_req = 1'b0;
      @(negedge clk);
    end
  endtask

  // BESM-6 short half instruction: {6'b0, opcode[5:0], addr[11:0]}.
  function automatic logic [23:0] short_i(input int op6, input int a12);
    short_i = {6'b0, op6[5:0], a12[11:0]};
  endfunction

  function automatic logic [23:0] s77(input int sub);
    s77 = short_i(6'd63, sub);
  endfunction

  function automatic logic [23:0] xta(input int a);
    xta = short_i(6'd8, a);
  endfunction

  function automatic logic [23:0] atx(input int a);
    atx = short_i(6'd0, a);
  endfunction

  // ---------------------------------------------------------------------
  // Scenario state.
  // ---------------------------------------------------------------------
  logic [47:0] rd_v;
  logic        err_v;
  integer      pulses_v;
  logic [1:0]  owner_v;
  integer      w_ready;
  integer      e_ready;
  integer      b_ready;
  integer      owner_wrap_seen;
  integer      owner_ext_seen;
  integer      first_ready;  // 1 = wrapper, 2 = external, 3 = boot
  integer      i;

  initial begin
    errors = 0;
    cases  = 0;
    cycles = 0;
    boot_writes = 0;
    ext_ready_total = 0;
    ext_ready_boot = 0;
    halt_seen_q = 1'b0;
    trap_seen_q = 1'b0;
    uart_rx_i = 1'b1;

    // =====================================================================
    // 1. Guest MMIO write/read of timer + UART CSRs through *77.
    // =====================================================================
    setup_reset(1'b0, 15'h0200, 1'b0, 1'b1);
    mem_clear;

    mem[15'h400] = {24'd0, TIM_COMPARE};  // timer compare CSR word address
    mem[15'h401] = 48'h0000000000AB;      // value to write
    mem[15'h402] = {24'd0, UART_BAUD};    // UART baud CSR word address
    mem[15'h403] = 48'h000000001234;      // value to write
    mem[15'h404] = {24'd0, BAD_MMIO};     // unmapped window

    // Set address, write timer compare, set address, read it back and store.
    // An extracode consumes its whole word, so each *77 on a left half is
    // followed by a filler right half and the next instruction is the next
    // word's left half.  The XTA/*77 pairs keep XTA on the left and *77 on the
    // right; both execute and the following word is still reached.
    mem[15'h200] = {xta(15'h400), s77(0)};
    mem[15'h201] = {xta(15'h401), s77(1)};
    mem[15'h202] = {xta(15'h400), s77(0)};
    mem[15'h203] = {s77(2), 24'd0};
    mem[15'h204] = {atx(15'h300), 24'd0};
    // Same for the UART baud register.
    mem[15'h205] = {xta(15'h402), s77(0)};
    mem[15'h206] = {xta(15'h403), s77(1)};
    mem[15'h207] = {xta(15'h402), s77(0)};
    mem[15'h208] = {s77(2), 24'd0};
    mem[15'h209] = {atx(15'h301), 24'd0};
    mem[15'h20A] = {H_STOP, 24'd0};

    release_reset;
    release_external_boot;

    begin : guest_wait
      integer w;
      w = 0;
      while (!halt_seen_q && !trap_seen_q && w < 6000) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(halt_seen_q, "guest MMIO program halted");
    chk(!trap_seen_q && !trap_o, "guest MMIO no trap");
    repeat (20) @(negedge clk);
    chk(mem[15'h300] == 48'hAB, "guest MMIO timer read stored A=0xAB");
    chk(mem[15'h301] == 48'h1234, "guest MMIO UART read stored A=0x1234");

    // Verify through the external sys_* master that the bridge CSRs hold the
    // values written by the guest, proving the dispatcher->bridge path.
    sys_bus(1'b0, TIM_COMPARE, 48'd0, rd_v, err_v);
    chk(!err_v && rd_v == 48'hAB, "timer compare CSR readback via sys_*");
    sys_bus(1'b0, UART_BAUD, 48'd0, rd_v, err_v);
    chk(!err_v && rd_v == 48'h1234, "UART baud CSR readback via sys_*");
    chk(a_o == 48'h1234, "A holds last guest read value");
    $display("SERVICE_FABRIC_GUEST timer=%012h uart=%012h K=%0o H=%0d",
             mem[15'h300], mem[15'h301], k_o, h_o);

    // =====================================================================
    // 2. Unmapped guest MMIO traps.
    // =====================================================================
    setup_reset(1'b0, 15'h0200, 1'b0, 1'b1);
    mem_clear;
    mem[15'h404] = {24'd0, BAD_MMIO};
    mem[15'h200] = {xta(15'h404), s77(0)};
    mem[15'h201] = {s77(2), H_STOP};
    release_reset;
    release_external_boot;

    begin : trap_wait
      integer w;
      w = 0;
      while (!trap_seen_q && w < 4000) begin
        @(negedge clk);
        w = w + 1;
      end
    end
    chk(trap_seen_q, "unmapped guest MMIO traps");
    chk(!halt_seen_q, "unmapped guest MMIO did not halt");
    $display("SERVICE_FABRIC_TRAP trap=%0d K=%0o H=%0d", trap_o, k_o, h_o);

    // =====================================================================
    // 3. External DMA write/read while the wrapper is idle.
    // =====================================================================
    setup_reset(1'b0, 15'h0200, 1'b0, 1'b1);
    mem_clear;
    release_reset;
    // boot_load_i remains 1, so the CPU is held and the wrapper is idle.
    ext_bus(1'b1, DMA_ADDR, 48'h1122_3344_5566, rd_v, err_v, pulses_v,
            owner_v);
    chk(!err_v, "external DMA write no error");
    chk(pulses_v == 1, "external DMA write one completion");
    chk(owner_v == 2'd3, "external DMA ownership flag");
    repeat (4) @(negedge clk);
    chk(mem[DMA_ADDR[14:0]] == 48'h1122_3344_5566,
        "external DMA wrote SRAM");

    ext_bus(1'b0, DMA_ADDR, 48'd0, rd_v, err_v, pulses_v, owner_v);
    chk(!err_v, "external DMA read no error");
    chk(pulses_v == 1, "external DMA read one completion");
    chk(rd_v == 48'h1122_3344_5566, "external DMA read data");
    chk(owner_v == 2'd3, "external DMA read ownership flag");
    chk(ext_grant_total == 2, "external DMA grant exposed once per transaction");
    $display("SERVICE_FABRIC_DMA data=%012h owner=%0d", rd_v, owner_v);

    // =====================================================================
    // 4. Cold boot: external DMA request waits; boot copy wins.
    // =====================================================================
    setup_reset(1'b1, 15'd0, 1'b0, 1'b1);
    mem_clear;
    @(negedge clk);
    ext_req   = 1'b1;
    ext_write = 1'b1;
    ext_addr  = DMA_ADDR;
    ext_wdata = 48'hDEAD_BEEF_0001;
    ext_be    = 6'h3F;
    ext_size  = 2'd0;
    release_reset;

    begin : boot_wait
      integer w;
      w = 0;
      while (!boot_done_o && !boot_error_o && w < 6000) begin
        @(negedge clk);
        w = w + 1;
      end
    end
    chk(boot_done_o && !boot_error_o, "cold boot completed");
    chk(boot_writes == 21, "21 bootstrap writes during boot");
    chk(ext_ready_boot == 0, "external DMA not served during boot");
    chk(service_boot_mode_o == 1'b0, "service bus left boot mode");

    begin : ext_after_boot
      integer w;
      w = 0;
      while ((ext_ready_total < 1) && w < 6000) begin
        @(negedge clk);
        w = w + 1;
      end
    end
    chk(ext_ready_total >= 1, "external DMA served after boot");
    chk(ext_owner_q == 2'd3, "external DMA owns post-boot transaction");
    repeat (6) @(negedge clk);
    chk(ext_ready_total == 1, "external DMA completed exactly once after boot");
    chk(mem[DMA_ADDR[14:0]] == 48'hDEAD_BEEF_0001,
        "external DMA post-boot write reached SRAM");
    @(negedge clk);
    ext_req = 1'b0;
    $display("SERVICE_FABRIC_BOOT writes=%0d ext_during_boot=%0d ext_total=%0d",
             boot_writes, ext_ready_boot, ext_ready_total);

    // =====================================================================
    // 5. Direct arbiter: wrapper priority, no duplicate, starvation escape.
    // =====================================================================
    setup_reset(1'b0, 15'd0, 1'b0, 1'b1);
    release_reset;

    // 5a. Both wrapper and DMA request: wrapper wins first, then the held
    //     requests cannot be accepted twice; DMA is served on the next grant.
    @(negedge clk);
    arb_m_wrap_req = 1'b1;
    arb_m_ext_req  = 1'b1;
    #1;
    chk(arb_grant == 3'b010, "wrapper grant is one-hot");
    w_ready = 0;
    e_ready = 0;
    owner_wrap_seen = 0;
    owner_ext_seen  = 0;
    for (i = 0; i < 12; i = i + 1) begin
      @(posedge clk);
      #1;
      if (arb_m_wrap_ready) begin
        w_ready = w_ready + 1;
        if (arb_owner == 2'd2)
          owner_wrap_seen = owner_wrap_seen + 1;
      end
      if (arb_m_ext_ready) begin
        e_ready = e_ready + 1;
        if (arb_owner == 2'd3)
          owner_ext_seen = owner_ext_seen + 1;
      end
    end
    chk(w_ready == 1, "wrapper granted exactly once while DMA held");
    chk(e_ready == 1, "DMA granted exactly once while wrapper held");
    chk(owner_wrap_seen == 1, "wrapper ownership reported");
    chk(owner_ext_seen == 1, "DMA ownership reported");
    chk(arb_ext_grants == 1, "DMA grant is one-hot");
    chk(arb_bad_grants == 0, "no multi-bit grants");
    @(negedge clk);
    arb_m_wrap_req = 1'b0;
    arb_m_ext_req  = 1'b0;
    repeat (3) @(posedge clk);

    // 5b. Starvation escape: DMA waits during boot_active, then is promoted
    //     ahead of a newly requesting wrapper even though the wrapper has
    //     static priority.
    @(negedge clk);
    arb_boot_active = 1'b1;
    arb_m_ext_req   = 1'b1;
    repeat (10) @(posedge clk);
    chk(arb_m_ext_ready == 1'b0, "no DMA grant during boot ownership");

    @(negedge clk);
    arb_boot_active = 1'b0;
    arb_m_wrap_req  = 1'b1;
    first_ready = 0;
    e_ready = 0;
    w_ready = 0;
    for (i = 0; i < 8; i = i + 1) begin
      @(posedge clk);
      #1;
      if (arb_m_ext_ready) begin
        e_ready = e_ready + 1;
        if (first_ready == 0)
          first_ready = 2;
      end
      if (arb_m_wrap_ready) begin
        w_ready = w_ready + 1;
        if (first_ready == 0)
          first_ready = 1;
      end
    end
    chk(first_ready == 2, "aged DMA promoted ahead of wrapper");
    chk(e_ready == 1, "aged DMA completed once");
    chk(w_ready == 1, "wrapper completed after DMA escape");
    @(negedge clk);
    arb_m_wrap_req = 1'b0;
    arb_m_ext_req  = 1'b0;

    repeat (3) @(negedge clk);
    arb_boot_active = 1'b1;
    arb_m_boot_req = 1'b1;
    #1;
    chk(arb_grant == 3'b001, "boot grant is one-hot");

    if (errors == 0)
      $display("TB_BESM6_SERVICE_FABRIC PASS cases=%0d cycles=%0d",
               cases, cycles);
    else
      $display("TB_BESM6_SERVICE_FABRIC FAIL cases=%0d errors=%0d",
               cases, errors);
    $finish;
  end

endmodule

`endif  // TB_BESM6_SERVICE_FABRIC_SV
