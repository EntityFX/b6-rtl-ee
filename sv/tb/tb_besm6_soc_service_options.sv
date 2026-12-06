// Directed complete-SoC service option test.  Instructions enter only through
// the normal SRAM/direct-entry boundary; hierarchy is used for observation,
// never to force or inject the extracode handshake.
module tb_besm6_soc_service_options #(
  parameter bit MATH = 1, PRINT = 1, MEDIA = 1,
  parameter bit EXPECT_MATH = 1, EXPECT_PRINT = 1, EXPECT_MEDIA = 1
);
  logic clk = 0, rst = 1, boot_load = 1;
  reg media_cfg_we = 0;
  always #5 clk = ~clk;

  wire sram_req, sram_write, char_we, print_finished;
  wire [14:0] sram_addr;
  wire [47:0] sram_wdata;
  wire [5:0] sram_be;
  reg sram_ready = 0;
  reg [47:0] mem [0:32767];
  wire xc_req, trap, unsupported, halt, commit;
  wire [6:0] xc_opcode;
  wire [63:0] retired;
  wire [7:0] char_data;
  wire volume_req, file_req, release_pulse, attach_pulse, media_rd, media_wr;
  wire [1:0] volume_index, volume_attach_index, file_op, attach_slot, attach_kind;
  wire [5:0] volume_attach_unit, file_unit, attach_unit;
  wire volume_attach_writable, file_write, attach_writable, attach_zero;
  wire [47:0] file_disc, file_name, release_mask, attach_mask, media_wr_data;
  wire [28:0] file_index;
  wire [13:0] file_zones;
  wire [20:0] media_rd_addr, media_wr_addr;

`ifdef SOC_OPTION_DEFAULTS
  besm6_soc_complete_top dut (
`else
  besm6_soc_complete_top #(.ENABLE_MATH(MATH), .ENABLE_PRINT(PRINT),
                           .ENABLE_MEDIA(MEDIA)) dut (
`endif
    .clk(clk), .rst(rst), .rst_repl_i({4{rst}}), .clear_i(1'b0),
    .privileged_i(1'b0), .boot_enable_i(1'b0), .boot_load_i(boot_load),
    .boot_k_i(15'h200), .boot_h_i(1'b0), .refresh_req_i(1'b0),
    .sram_req_o(sram_req), .sram_write_o(sram_write), .sram_addr_o(sram_addr),
    .sram_wdata_o(sram_wdata), .sram_be_o(sram_be),
    .sram_ready_i(sram_ready), .sram_rdata_i(mem[sram_addr]), .sram_error_i(1'b0),
    .uart_rx_i(1'b1), .irq_mask_i(8'hFF),
    .char_o(char_data), .char_we_o(char_we), .print_finished_o(print_finished),
    .volume_query_req_o(volume_req), .volume_query_index_o(volume_index),
    .volume_attach_index_o(volume_attach_index), .volume_attach_unit_o(volume_attach_unit),
    .volume_attach_writable_o(volume_attach_writable),
    .file_req_o(file_req), .file_op_o(file_op), .file_disc_o(file_disc),
    .file_name_o(file_name), .file_unit_o(file_unit), .file_index_o(file_index),
    .file_zones_o(file_zones), .file_write_o(file_write),
    .release_pulse_o(release_pulse), .release_mask_o(release_mask),
    .attach_pulse_o(attach_pulse), .attach_mask_o(attach_mask), .attach_unit_o(attach_unit),
    .attach_slot_o(attach_slot), .attach_writable_o(attach_writable),
    .attach_kind_o(attach_kind), .attach_zero_o(attach_zero),
    .media_mem_rd_req_o(media_rd), .media_mem_rd_addr_o(media_rd_addr),
    .media_mem_wr_req_o(media_wr), .media_mem_wr_addr_o(media_wr_addr),
    .media_mem_wr_wdata_o(media_wr_data),
    // Mount drum unit 24 once so the enabled media service has a real unit.
    // Disabled media ignores the configuration and must stay quiescent.
    .media_config_we_i(media_cfg_we), .media_unit_i(6'd24),
    .media_tape_id_i(48'd0), .media_present_i(1'b1),
    .media_writable_i(1'b1),
    .xc_req_o(xc_req), .xc_opcode_o(xc_opcode), .commit_o(commit),
    .trap_o(trap), .unsupported_o(unsupported), .halt_o(halt), .retired_o(retired)
  );

  always @(posedge clk) begin
    if (rst) sram_ready <= 0;
    else sram_ready <= sram_req;
    if (!rst && sram_req && sram_write && sram_ready)
      mem[sram_addr] <= sram_wdata;
  end

  integer service, expected_enabled, cycles, req_seen, done_episodes, chars, k;
  integer disabled_reply, cpu_trap_seen, halt_seen;
  reg done_prev;
  reg [6:0] expected_opcode;
  reg [23:0] instruction;
  initial begin
    if (!$value$plusargs("SERVICE=%d", service)) $fatal(1, "missing SERVICE");
    case (service)
      0: begin expected_opcode = 7'o50; instruction = 24'h028000; expected_enabled = EXPECT_MATH; end
      1: begin expected_opcode = 7'o64; instruction = 24'h034202; expected_enabled = EXPECT_PRINT; end
      2: begin expected_opcode = 7'o70; instruction = 24'h0381C0; expected_enabled = EXPECT_MEDIA; end
      default: $fatal(1, "invalid service");
    endcase
    // Start from a defined image: otherwise a transient fetch of any
    // uninitialised word decodes as X and raises a false unsupported pulse.
    for (k = 0; k < 32768; k = k + 1) mem[k] = 48'd0;
    // Real E64 hello payload. Math uses E50 sqrt(0); disabled E70 need not
    // have a valid media descriptor because its engine must never start.
    mem[15'h200] = {instruction, 24'd0};
    mem[15'h201] = 48'h0d8000000000; // STOP after the extracode
    mem[15'h202] = 48'h000204000000;
    mem[15'h203] = 48'h000000800000;
    mem[15'h204] = 48'h2d427a000000;
    // E70 disk read, unit 24, zone 0, page 3 -> memory 0x0C00.  The media
    // engine reads this control word from SRAM through the service arbiter.
    mem[15'h1C0] = (48'd1 << 39) | (48'd24 << 12) | (48'd3 << 30);
    req_seen = 0; done_episodes = 0; chars = 0; disabled_reply = 0;
    cpu_trap_seen = 0; halt_seen = 0; done_prev = 0;
    repeat (4) @(negedge clk);
    rst = 0;
    // One configuration pulse mounts unit 24; holding config_we high would
    // keep the rebuild engine busy and prevent the service from starting.
    @(negedge clk); media_cfg_we = 1;
    @(negedge clk); media_cfg_we = 0;
    repeat (40) @(negedge clk);
    boot_load = 0;
    // Media completes a full 0x800-word block transfer; math/print halt much
    // earlier, so use one generous bound for all three cases.
    for (cycles = 0; cycles < 20000; cycles = cycles + 1) begin
      @(negedge clk);
      // Parameters must reach the wrapper, and defines must restrict them.
      if ((dut.u_xc.ENABLE_MATH !== MATH) || (dut.u_xc.ENABLE_PRINT !== PRINT) ||
          (dut.u_xc.ENABLE_MEDIA !== MEDIA)) $fatal(1, "parameter propagation");
      if ((dut.u_xc.ENABLE_MATH && dut.u_xc.LEGACY_MATH_ENABLED) !== EXPECT_MATH ||
          (dut.u_xc.ENABLE_PRINT && dut.u_xc.LEGACY_PRINT_ENABLED) !== EXPECT_PRINT ||
          (dut.u_xc.ENABLE_MEDIA && dut.u_xc.LEGACY_MEDIA_ENABLED) !== EXPECT_MEDIA)
        $fatal(1, "effective service mismatch");
      if (!EXPECT_PRINT && print_finished !== 1'b1) $fatal(1, "print default");
      if (!EXPECT_MEDIA && {volume_req, volume_index, volume_attach_index,
          volume_attach_unit, volume_attach_writable, file_req, file_op, file_disc,
          file_name, file_unit, file_index, file_zones, file_write, release_pulse,
          release_mask, attach_pulse, attach_mask, attach_unit, attach_slot,
          attach_writable, attach_kind, attach_zero, media_rd, media_rd_addr,
          media_wr, media_wr_addr, media_wr_data} !== '0)
        $fatal(1, "disabled media boundary not quiescent");
      if (xc_req) begin
        if (xc_opcode !== expected_opcode) $fatal(1, "unexpected XC opcode %o", xc_opcode);
        req_seen = 1;
      end
      if (char_we) chars = chars + 1;
      if (dut.xc_done && !done_prev) begin
        done_episodes = done_episodes + 1;
        if (!req_seen || !xc_req) $fatal(1, "completion without guest request");
        if (!expected_enabled) begin
          if (dut.xc_trap !== 1'b1 || dut.xc_unsupported !== 1'b1 ||
              dut.xc_a_we !== 1'b0 || dut.xc_r_we !== 1'b0 || dut.xc_halt !== 1'b0)
            $fatal(1, "disabled service falsely completed successfully");
          disabled_reply = 1;
        end else if (dut.xc_trap !== 1'b0 || dut.xc_unsupported !== 1'b0)
          $fatal(1, "enabled positive control trapped");
      end
      done_prev = dut.xc_done;
      if (trap || unsupported) cpu_trap_seen = 1;
      if (halt) halt_seen = 1;
      if (!expected_enabled && (char_we || dut.xc_mem_req || media_rd || media_wr || volume_req || file_req))
        $fatal(1, "disabled request caused service side effect");
      // Observe after terminal state too, so a second completion cannot hide.
      if (cycles == 19999) begin
        if (!req_seen || done_episodes != 1) $fatal(1, "request=%0d completion episodes=%0d", req_seen, done_episodes);
        if (!expected_enabled) begin
          // A rejected extracode retires once and terminates through the CPU
          // trap path; it must not halt as if the service had succeeded.
          if (!disabled_reply || !cpu_trap_seen || !halt_seen || retired != 1 || chars != 0)
            $fatal(1, "disabled terminal reply=%0d trap=%0d halt=%0d retired=%0d chars=%0d", disabled_reply, cpu_trap_seen, halt_seen, retired, chars);
        end else begin
          if (!halt_seen || cpu_trap_seen || retired != 2) $fatal(1, "positive terminal halt=%0d trap=%0d retired=%0d", halt_seen, cpu_trap_seen, retired);
          if (service == 1 && chars != 3) $fatal(1, "print chars=%0d", chars);
        end
      end
    end
    $display("SOC_SERVICE_OPTIONS PASS service=%0d enabled=%0d completion=%0d chars=%0d", service, expected_enabled, done_episodes, chars);
    $finish;
  end
endmodule
