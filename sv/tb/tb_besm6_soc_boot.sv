// tb_besm6_soc_boot -- cold-start plumbing test for besm6_soc_boot_top.
//
// This test proves the ROM -> RAM bootstrap plumbing and reset vector only:
//
//   * the 21 constant bootstrap words are copied into a zeroed SRAM through
//     the SoC service bus;
//   * neighbours around the two copied blocks stay zero;
//   * the CPU is released with K = 1032 (0o2010), H = 0;
//   * the first instruction fetch reads 0o2010 from SRAM, not from the ROM
//     overlay, and gets 48'h1A7FFB038602;
//   * no trap/unsupported condition appears in the first post-boot cycles.
//
// It deliberately stops before executing the 12-word loader.  This is NOT a
// full MONSYS OS boot: no loader body, devices, MMU map or service stack is
// exercised.
`ifndef TB_BESM6_SOC_BOOT_SV
`define TB_BESM6_SOC_BOOT_SV

module tb_besm6_soc_boot;
  localparam logic [47:0] FIRST_LOADER = 48'h1A7FFB038602;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        clear_i;
  logic        privileged_i;

  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_load_o;
  logic        boot_overlay_en_o;
  logic        boot_done_o;
  logic        copy_busy_o;
  logic        copy_done_o;
  logic        error_o;

  logic        boot_ov_hit_o;
  logic [47:0] boot_ov_rdata_o;

  logic        refresh_req_i;
  logic        refresh_ack_o;

  logic        ext_service_req_i;
  logic        ext_service_write_i;
  logic [23:0] ext_service_addr_i;
  logic [47:0] ext_service_wdata_i;
  logic [5:0]  ext_service_be_i;
  logic [1:0]  ext_service_size_i;
  logic        ext_service_ready_o;
  logic [47:0] ext_service_rdata_o;
  logic        ext_service_error_o;

  logic        service_copy_mode_o;
  logic        service_req_o;
  logic        service_write_o;
  logic [23:0] service_addr_o;
  logic [47:0] service_wdata_o;
  logic [5:0]  service_be_o;
  logic [1:0]  service_size_o;
  logic        service_ready_o;
  logic [47:0] service_rdata_o;
  logic        service_error_o;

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

  logic        xc_req_o;
  logic [6:0]  xc_opcode_o;
  logic [14:0] xc_ea_o;
  logic [14:0] xc_m14_o;
  logic [47:0] xc_a_o;
  logic [5:0]  xc_r_o;
  logic [14:0] xc_return_k_o;
  logic        xc_return_h_o;
  logic        xc_supervisor_o;
  logic        xc_privileged_o;
  logic        xc_done_i;
  logic [47:0] xc_a_i;
  logic        xc_a_we_i;
  logic [5:0]  xc_r_i;
  logic        xc_r_we_i;
  logic        xc_halt_i;
  logic        xc_trap_i;
  logic        xc_unsupported_i;
  logic        xc_vector_i;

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

  // Simple synchronous 32K x 48 SRAM model.  One access is started by
  // sram_req_o; ready is returned on the following cycle.
  logic [47:0] mem [0:32767];
  logic        sram_ready_q;

  // Post-boot fetch capture.
  logic        fetch_seen;
  logic [47:0] fetch_data_q;
  logic        fetch_overlay_en_q;
  logic        fetch_ov_hit_q;
  logic [47:0] fetch_ov_data_q;

  integer i;
  integer boot_cycles;
  integer fetch_cycles;
  integer service_writes;
  integer errors;
  integer mem_words;
  logic   trap_seen;
  logic   boot_hold_violation;

  always #5 clk = ~clk;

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

  // The CPU only ever issues the first post-boot fetch to 0o2010 here.  This
  // captures the word the fetch path actually receives from SRAM and the
  // overlay view at the same address (which must be disabled).
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      fetch_seen          <= 1'b0;
      fetch_data_q        <= 48'd0;
      fetch_overlay_en_q  <= 1'b1;
      fetch_ov_hit_q      <= 1'b0;
      fetch_ov_data_q     <= 48'd0;
    end else if (!fetch_seen && boot_done_o && sram_req_o &&
                 sram_ready_i && !sram_write_o &&
                 (sram_addr_o == 15'd1032)) begin
      fetch_seen         <= 1'b1;
      fetch_data_q       <= sram_rdata_i;
      fetch_overlay_en_q <= boot_overlay_en_o;
      fetch_ov_hit_q     <= boot_ov_hit_o;
      fetch_ov_data_q    <= boot_ov_rdata_o;
    end
  end

  // Count bootstrap copies accepted on the service bus.
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      service_writes <= 0;
    else if (service_copy_mode_o && service_req_o && service_write_o &&
             service_ready_o)
      service_writes <= service_writes + 1;
  end

  // The CPU must not be released before the copy and drain are complete.
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      boot_hold_violation <= 1'b0;
    else if (!boot_done_o && !boot_load_o)
      boot_hold_violation <= 1'b1;
  end

  // All 21 constants of the MONSYS bootstrap image, repeated here so the test
  // does not compare the copied words against the same ROM module.
  function automatic logic [47:0] expected_word(input logic [14:0] addr);
    begin
      case (addr)
        15'd1032: expected_word = 48'h1A7FFB038602;
        15'd1033: expected_word = 48'h0080FF000608;
        15'd1034: expected_word = 48'h0080F3000040;
        15'd1035: expected_word = 48'hFA5701090000;
        15'd1036: expected_word = 48'h138608090000;
        15'd1037: expected_word = 48'h1F840C02200F;
        15'd1038: expected_word = 48'h0001CE0381CF;
        15'd1039: expected_word = 48'h00800F02000E;
        15'd1040: expected_word = 48'hE0000200B601;
        15'd1041: expected_word = 48'h00000F008600;
        15'd1042: expected_word = 48'hE00000DA03BB;
        15'd1043: expected_word = 48'hFC0000090000;
        15'd1536: expected_word = 48'hA6EC35D2386C;
        15'd1537: expected_word = 48'h000000000008;
        15'd1538: expected_word = 48'h80C000011081;
        15'd1539: expected_word = 48'h000000010000;
        15'd1540: expected_word = 48'h00C000011007;
        15'd1541: expected_word = 48'h000000011000;
        15'd1542: expected_word = 48'h00C000011008;
        15'd1543: expected_word = 48'h000000011001;
        15'd1544: expected_word = 48'h00C00001101D;
        default:  expected_word = 48'd0;
      endcase
    end
  endfunction

  task automatic check_word(input logic [14:0] addr);
    begin
      if (mem[addr] !== expected_word(addr)) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR word addr=%0o got=%h want=%h",
                 addr, mem[addr], expected_word(addr));
      end
    end
  endtask

  task automatic check_zero(input logic [14:0] addr);
    begin
      if (mem[addr] !== 48'd0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR neighbour addr=%0o got=%h want=0",
                 addr, mem[addr]);
      end
    end
  endtask

  besm6_soc_boot_top dut (
    .clk(clk),
    .rst(rst),

    .clear_i(clear_i),
    .privileged_i(privileged_i),

    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_load_o(boot_load_o),
    .boot_overlay_en_o(boot_overlay_en_o),
    .boot_done_o(boot_done_o),
    .copy_busy_o(copy_busy_o),
    .copy_done_o(copy_done_o),
    .error_o(error_o),

    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .ext_service_req_i(ext_service_req_i),
    .ext_service_write_i(ext_service_write_i),
    .ext_service_addr_i(ext_service_addr_i),
    .ext_service_wdata_i(ext_service_wdata_i),
    .ext_service_be_i(ext_service_be_i),
    .ext_service_size_i(ext_service_size_i),
    .ext_service_ready_o(ext_service_ready_o),
    .ext_service_rdata_o(ext_service_rdata_o),
    .ext_service_error_o(ext_service_error_o),

    .service_copy_mode_o(service_copy_mode_o),
    .service_req_o(service_req_o),
    .service_write_o(service_write_o),
    .service_addr_o(service_addr_o),
    .service_wdata_o(service_wdata_o),
    .service_be_o(service_be_o),
    .service_size_o(service_size_o),
    .service_ready_o(service_ready_o),
    .service_rdata_o(service_rdata_o),
    .service_error_o(service_error_o),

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

    .xc_req_o(xc_req_o),
    .xc_opcode_o(xc_opcode_o),
    .xc_ea_o(xc_ea_o),
    .xc_m14_o(xc_m14_o),
    .xc_a_o(xc_a_o),
    .xc_r_o(xc_r_o),
    .xc_return_k_o(xc_return_k_o),
    .xc_return_h_o(xc_return_h_o),
    .xc_supervisor_o(xc_supervisor_o),
    .xc_privileged_o(xc_privileged_o),
    .xc_done_i(xc_done_i),
    .xc_a_i(xc_a_i),
    .xc_a_we_i(xc_a_we_i),
    .xc_r_i(xc_r_i),
    .xc_r_we_i(xc_r_we_i),
    .xc_halt_i(xc_halt_i),
    .xc_trap_i(xc_trap_i),
    .xc_unsupported_i(xc_unsupported_i),
    .xc_vector_i(xc_vector_i),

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

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;

    clear_i              = 1'b0;
    privileged_i         = 1'b0;
    refresh_req_i        = 1'b0;
    ext_service_req_i    = 1'b0;
    ext_service_write_i  = 1'b0;
    ext_service_addr_i   = 24'd0;
    ext_service_wdata_i  = 48'd0;
    ext_service_be_i     = 6'd0;
    ext_service_size_i   = 2'd0;
    xc_done_i            = 1'b0;
    xc_a_i               = 48'd0;
    xc_a_we_i            = 1'b0;
    xc_r_i               = 6'd0;
    xc_r_we_i            = 1'b0;
    xc_halt_i            = 1'b0;
    xc_trap_i            = 1'b0;
    xc_unsupported_i     = 1'b0;
    xc_vector_i          = 1'b0;
    errors               = 0;
    boot_cycles          = 0;
    fetch_cycles         = 0;
    trap_seen            = 1'b0;

    // Reset with zeroed RAM.
    repeat (4) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    // The CPU must be held during the copy.
    if (boot_load_o !== 1'b1 || boot_overlay_en_o !== 1'b1) begin
      errors = errors + 1;
      $display("SOC_BOOT_ERROR cpu not held at reset release load=%b overlay=%b",
               boot_load_o, boot_overlay_en_o);
    end

    // Wait for copy + write-queue drain + reset-vector pulse.
    while (!boot_done_o && !error_o && boot_cycles < 4000) begin
      @(negedge clk);
      boot_cycles = boot_cycles + 1;
    end

    if (error_o || !boot_done_o) begin
      errors = errors + 1;
      $display("SOC_BOOT_ERROR boot timeout cycles=%0d done=%b error=%b busy=%b",
               boot_cycles, boot_done_o, error_o, copy_busy_o);
    end else begin
      // (c) CPU reset vector and released state.
      if (boot_reset_k_o !== 15'd1032 || boot_reset_h_o !== 1'b0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR reset vector K=%0o H=%0d",
                 boot_reset_k_o, boot_reset_h_o);
      end
      if (k_o !== 15'd1032 || h_o !== 1'b0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR CPU boot K=%0o H=%0d want K=2010 H=0",
                 k_o, h_o);
      end
      if (boot_load_o !== 1'b0 || boot_overlay_en_o !== 1'b0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR CPU release load=%b overlay=%b",
                 boot_load_o, boot_overlay_en_o);
      end
      if (copy_busy_o !== 1'b0 || copy_done_o !== 1'b1 || error_o !== 1'b0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR copy terminal busy=%b done=%b error=%b",
                 copy_busy_o, copy_done_o, error_o);
      end
      if (service_writes != 21) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR service writes=%0d want=21", service_writes);
      end
      if (boot_hold_violation) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR boot_load released before boot_done");
      end

      // (a) all 21 copied words.
      mem_words = 0;
      for (i = 0; i < 12; i = i + 1) begin
        check_word(15'd1032 + i[14:0]);
        mem_words = mem_words + 1;
      end
      for (i = 0; i < 9; i = i + 1) begin
        check_word(15'd1536 + i[14:0]);
        mem_words = mem_words + 1;
      end

      // (b) neighbours around both blocks stay untouched.
      check_zero(15'd1030);
      check_zero(15'd1031);
      check_zero(15'd1044);
      check_zero(15'd1045);
      check_zero(15'd1534);
      check_zero(15'd1535);
      check_zero(15'd1545);
      check_zero(15'd1546);
      check_zero(15'd0);
      check_zero(15'd1);

      // After boot the selected service master is the tied-off external port.
      if (service_copy_mode_o !== 1'b0 || service_req_o !== 1'b0 ||
          service_write_o !== 1'b0 || service_be_o !== 6'd0 ||
          service_size_o !== 2'd0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR service not idle mode=%b req=%b write=%b be=%h size=%0d",
                 service_copy_mode_o, service_req_o, service_write_o,
                 service_be_o, service_size_o);
      end
      if (page_fault_o !== 1'b0 || write_error_o !== 1'b0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR memory status page_fault=%b write_error=%b",
                 page_fault_o, write_error_o);
      end

      $display("SOC_BOOT_COPY words=%0d service_writes=%0d busy=%b done=%b error=%b cycles=%0d",
               mem_words, service_writes, copy_busy_o, copy_done_o, error_o,
               boot_cycles);
      $display("SOC_BOOT_VECTOR reset_K=%0o reset_H=%0d cpu_K=%0o cpu_H=%0d boot_load=%b overlay=%b",
               boot_reset_k_o, boot_reset_h_o, k_o, h_o, boot_load_o,
               boot_overlay_en_o);
      $display("SOC_BOOT_SERVICE idle=1 mode=%b req=%b write=%b",
               service_copy_mode_o, service_req_o, service_write_o);
    end

    // (d)/(e) Wait for the first post-boot fetch and watch for a trap for at
    // least the first eight released cycles.  The loader is not executed.
    while ((!fetch_seen || fetch_cycles < 8) && fetch_cycles < 200) begin
      @(negedge clk);
      fetch_cycles = fetch_cycles + 1;
      if (trap_o || unsupported_o)
        trap_seen = 1'b1;
    end

    if (!fetch_seen) begin
      errors = errors + 1;
      $display("SOC_BOOT_ERROR no fetch of 2010 cycles=%0d K=%0o H=%0d trap=%b unsupported=%b",
               fetch_cycles, k_o, h_o, trap_o, unsupported_o);
    end else begin
      if (fetch_data_q !== FIRST_LOADER) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR fetch data=%h want=%h",
                 fetch_data_q, FIRST_LOADER);
      end
      if (fetch_overlay_en_q !== 1'b0) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR fetch used enabled overlay=%b",
                 fetch_overlay_en_q);
      end
      // The overlay view still decodes 0o2010, but it was disabled for the
      // fetch; this is the explicit RAM-vs-overlay distinction.
      if (fetch_ov_hit_q !== 1'b1 || fetch_ov_data_q !== FIRST_LOADER) begin
        errors = errors + 1;
        $display("SOC_BOOT_ERROR overlay view hit=%b data=%h",
                 fetch_ov_hit_q, fetch_ov_data_q);
      end
      $display("SOC_BOOT_FETCH addr=2010 data=%h overlay_en=%b ov_hit=%b ov_data=%h cycles=%0d",
               fetch_data_q, fetch_overlay_en_q, fetch_ov_hit_q,
               fetch_ov_data_q, fetch_cycles);
    end

    if (trap_seen || trap_o || unsupported_o) begin
      errors = errors + 1;
      $display("SOC_BOOT_ERROR trap in first post-boot cycles trap=%b unsupported=%b cycles=%0d",
               trap_o, unsupported_o, fetch_cycles);
    end else begin
      $display("SOC_BOOT_TRAP none cycles=%0d", fetch_cycles);
    end

    if (errors == 0)
      $display("TB_BESM6_SOC_BOOT PASS words=21 cycles=%0d fetch_cycles=%0d",
               boot_cycles, fetch_cycles);
    else
      $display("TB_BESM6_SOC_BOOT FAIL errors=%0d cycles=%0d fetch_cycles=%0d",
               errors, boot_cycles, fetch_cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SOC_BOOT_SV
