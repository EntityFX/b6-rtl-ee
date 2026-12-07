// Machine testbench: CPU + external extracode wrapper + 32K x 48 RAM.
//
// It loads a hex word image with +MEM, boots at K=0o1000/H=0 and records the
// GOST character stream produced by the external *64/*71 services.  Modes:
//   +EXPECT=1  hello.mem  -> chars 2D 42 FE ("HI" + end-of-line), STOP at
//                            K=0o1001/H=1, retired=2, A=0
//   +EXPECT=2  smoke.mem  -> no characters, A=0x123456789ABC, K=0o1001/H=1
// Anything else only prints the observed state (diagnostic mode).
//
// The media service keeps its image/plusarg preload behind
// `BESM6_SIM_PRELOAD`, so machine/Dhrystone runs that pass +DISK, +DRUM*,
// +VOLUME*, +DISK_UNIT, +TAPE_ID or +DISK_RW must compile with
// -DBESM6_SIM_PRELOAD (the Python test commands do).  Dynamic volumes are
// selected by +VOLUME<n>=<hex> +VOLUME<n>_ID=<hex> +VOLUME<n>_RW=0|1 and
// optionally +VOLUME<n>_PRESENT=0|1; legacy +DISK loads slot0 plus the physIo
// clone.
//
// This is an RTL execution harness, not a guest-OS boot or synthesis proof.
`ifndef BESM6_MACHINE_TB_SV
`define BESM6_MACHINE_TB_SV

module besm6_machine_tb;
`ifdef BESM6_HYBRID_KEYBOARD
  // Optional live-window character sink.  Only the -Keyboard hybrid build
  // defines this; the batch build has no extra DPI dependency.
  import "DPI-C" function void sim_char_out(input int ch);
`endif

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        boot_load;
  logic [14:0] boot_k;
  logic        boot_h;
  logic        clear;
  logic        privileged;
  logic        phase_fetch;
  logic        fetch_valid;
  logic [47:0] fetch_data;
  logic        fault;
  logic        completion_held;
  logic [14:0] debug_cont;

  logic        mem_req;
  logic        mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata;
  logic        mem_ready;
  logic [47:0] mem_rdata;
  logic [14:0] fetch_addr;

  logic [7:0]  char_o;
  logic        char_we;
  logic        print_finish_now, print_finished;

  logic        media_we;
  logic [1:0]  media_sel;
  logic [14:0] media_addr;
  logic [47:0] media_wdata;
  logic [47:0] media_rdata;
  logic        media_config_we;
  logic [5:0]  media_unit;
  logic [47:0] media_tape_id;
  logic        media_present;
  logic        media_writable;

  // External volume catalog (media -> sim memory query handshake).
  logic        volume_query_req;
  logic [1:0]  volume_query_index;
  logic        volume_query_ack;
  logic [47:0] volume_query_id;
  logic        volume_query_present;
  logic        volume_query_writable;
  logic [1:0]  volume_attach_index;
  logic [5:0]  volume_attach_unit;
  logic        volume_attach_writable;

  logic        file_req;
  logic [1:0]  file_op;
  logic [47:0] file_disc;
  logic [47:0] file_name;
  logic [5:0]  file_unit;
  logic [28:0] file_index;
  logic [13:0] file_zones;
  logic        file_write;
  logic        file_ack;
  logic [28:0] file_offset;
  logic [5:0]  file_error;
  logic [1:0]  file_slot;
  logic        file_slot_valid;
  logic [8:0]  file_slot_zones;
  logic        release_pulse;
  logic [47:0] release_mask;
  logic        attach_pulse;
  logic [47:0] attach_mask;

  logic        media_mem_rd_req;
  logic [20:0] media_mem_rd_addr;
  logic        media_mem_rd_ready;
  logic [47:0] media_mem_rd_rdata;
  logic        media_mem_rd_error;
  logic        media_mem_wr_req;
  logic [20:0] media_mem_wr_addr;
  logic [47:0] media_mem_wr_wdata;
  logic        media_mem_wr_ready;
  logic        media_mem_wr_error;

  logic        halted, trap, unsupported, xc_unsup, xc_busy, ext_req;
  logic [63:0] retired;
  logic [6:0]  opcode;
  logic [1:0]  stage;
  logic [47:0] a, y;
  logic [5:0]  r;
  logic [14:0] k, c, ea, effective_addr;
  logic        h, c_active;
  logic [224:0] m_flat;

  integer cycles;
  integer expect_mode;
  integer bootk_arg;
  integer debug_cont_arg;
  integer boot_max;
  integer maxret_arg;
  integer trace_arg;
  integer tracefrom_arg;
  integer tracestride_arg;
  integer tracemem_arg;
  integer tracezero_arg;
  integer print_deferred_arg;
  integer e71diag_arg;
  integer print_guard;
  integer interactive_arg;
  integer maxc_given;
  integer nchars;
  integer char_fd;
  string  char_path;
  logic [7:0] chars [0:255];
  integer errors;
  string  fail_reason;
  string  dumpmem;
  logic [47:0] prev_word;
  logic [23:0] block_half;
  logic [14:0] trace_pc_q;
  logic        trace_h_q;
  logic [23:0] trace_w_q;
  logic [14:0] trace_next_k_q;
  logic        trace_next_h_q;

`ifdef BESM6_HYBRID_MEDIA
  // Hybrid media configuration.  The C++ model has no host file I/O, so the
  // testbench translates the same plusargs the RTL media memory model uses
  // into DPI loaders/configuration calls.
  import "DPI-C" function void besm6_media_dpi_load_drum(
    input int bank, input string path);
  import "DPI-C" function void besm6_media_dpi_load_disk(
    input int slot, input string path);
  import "DPI-C" function void besm6_media_dpi_copy_physio_from_slot(
    input int slot);
  import "DPI-C" function void besm6_media_dpi_configure_physio(
    input int present, input int mapped_drum);
  import "DPI-C" function void besm6_media_dpi_configure_volume(
    input int slot, input longint id, input int present, input int writable);
  import "DPI-C" function int besm6_media_dpi_configure_unit(
    input int unit, input longint tape_id, input int present, input int writable);
  import "DPI-C" function void besm6_media_dpi_set_file_catalog(input int on);
  import "DPI-C" function int besm6_media_dpi_add_file(
    input longint disc, input longint name, input int slot, input int zones);

  task automatic hybrid_media_config;
    string path;
    logic [47:0] tape_word;
    logic [47:0] file_disc, file_name;
    int unit_arg, rw_arg, map_arg, present_arg;
    int vol_rw, vol_present;
    int file_index, file_slot, file_zones, next_idx;
    bit has_vol;

    besm6_media_dpi_set_file_catalog($test$plusargs("FILE_CATALOG") ? 1 : 0);

    if ($value$plusargs("DRUM0=%s", path))
      besm6_media_dpi_load_drum(0, path);
    if ($value$plusargs("DRUM1=%s", path))
      besm6_media_dpi_load_drum(1, path);
    if ($value$plusargs("DRUM14=%s", path))
      besm6_media_dpi_load_drum(14, path);
    if ($value$plusargs("DRUM16=%s", path))
      besm6_media_dpi_load_drum(16, path);
    if ($value$plusargs("DRUM17=%s", path))
      besm6_media_dpi_load_drum(17, path);

    unit_arg = 24;
    rw_arg   = 1;
    map_arg  = 17;
    if ($value$plusargs("DISK=%s", path)) begin
      if ($value$plusargs("DISK_UNIT=%d", unit_arg))
        if (unit_arg < 24 || unit_arg > 55) unit_arg = 24;
      if ($value$plusargs("DISK_RW=%d", rw_arg)) ;
      if ($value$plusargs("MAP_DRUM=%d", map_arg))
        if (!((map_arg >= 0 && map_arg <= 31) || map_arg == 63)) map_arg = 17;
      tape_word = 48'd0;
      if ($value$plusargs("TAPE_ID=%h", tape_word)) ;
      besm6_media_dpi_load_disk(0, path);
      besm6_media_dpi_copy_physio_from_slot(0);
      besm6_media_dpi_configure_volume(0, longint'(tape_word), 1, rw_arg != 0);
      besm6_media_dpi_configure_unit(unit_arg, longint'(tape_word), 1,
                                     rw_arg != 0);
      besm6_media_dpi_configure_physio(1, map_arg);
    end

    // +VOLUME0..2 are dense catalog images.  Only touch a slot when a plusarg
    // names it, so +DISK slot 0 is not cleared by an absent +VOLUME0.
    has_vol = 1'b0;
    tape_word = 48'd0;
    vol_rw = 1; vol_present = 0;
    if ($value$plusargs("VOLUME0=%s", path)) begin
      besm6_media_dpi_load_disk(0, path);
      has_vol = 1'b1; vol_present = 1;
    end
    if ($value$plusargs("VOLUME0_ID=%h", tape_word)) has_vol = 1'b1;
    if ($value$plusargs("VOLUME0_RW=%d", vol_rw)) has_vol = 1'b1;
    if ($value$plusargs("VOLUME0_PRESENT=%d", present_arg)) begin
      has_vol = 1'b1; vol_present = (present_arg != 0);
    end
    if (has_vol)
      besm6_media_dpi_configure_volume(0, longint'(tape_word),
                                       vol_present, vol_rw != 0);

    has_vol = 1'b0;
    tape_word = 48'd0;
    vol_rw = 1; vol_present = 0;
    if ($value$plusargs("VOLUME1=%s", path)) begin
      besm6_media_dpi_load_disk(1, path);
      has_vol = 1'b1; vol_present = 1;
    end
    if ($value$plusargs("VOLUME1_ID=%h", tape_word)) has_vol = 1'b1;
    if ($value$plusargs("VOLUME1_RW=%d", vol_rw)) has_vol = 1'b1;
    if ($value$plusargs("VOLUME1_PRESENT=%d", present_arg)) begin
      has_vol = 1'b1; vol_present = (present_arg != 0);
    end
    if (has_vol)
      besm6_media_dpi_configure_volume(1, longint'(tape_word),
                                       vol_present, vol_rw != 0);

    has_vol = 1'b0;
    tape_word = 48'd0;
    vol_rw = 1; vol_present = 0;
    if ($value$plusargs("VOLUME2=%s", path)) begin
      besm6_media_dpi_load_disk(2, path);
      has_vol = 1'b1; vol_present = 1;
    end
    if ($value$plusargs("VOLUME2_ID=%h", tape_word)) has_vol = 1'b1;
    if ($value$plusargs("VOLUME2_RW=%d", vol_rw)) has_vol = 1'b1;
    if ($value$plusargs("VOLUME2_PRESENT=%d", present_arg)) begin
      has_vol = 1'b1; vol_present = (present_arg != 0);
    end
    if (has_vol)
      besm6_media_dpi_configure_volume(2, longint'(tape_word),
                                       vol_present, vol_rw != 0);

    if ($test$plusargs("FILE_CATALOG")) begin
      file_disc = 48'd0;
      file_name = 48'd0;
      file_index = 1;
      file_slot = 1;
      file_zones = 2;
      if ($value$plusargs("FILE_DISC=%h", file_disc)) ;
      if ($value$plusargs("FILE_NAME=%h", file_name)) ;
      if ($value$plusargs("FILE_INDEX=%d", file_index)) ;
      if ($value$plusargs("FILE_SLOT=%d", file_slot)) ;
      if ($value$plusargs("FILE_ZONES=%d", file_zones)) ;
      next_idx = 1;
      while (next_idx < file_index)
        next_idx = besm6_media_dpi_add_file(0, 0, -1, 0);
      besm6_media_dpi_add_file(longint'(file_disc), longint'(file_name),
                               file_slot, file_zones);
    end
  endtask
`endif

  always_ff @(posedge clk) begin
    if (!rst && char_we) begin
      if (nchars < 256)
        chars[nchars] <= char_o;
      nchars <= nchars + 1;
      if (char_fd != 0)
        $fwrite(char_fd, "%c", char_o);
`ifdef BESM6_HYBRID_KEYBOARD
      sim_char_out(int'(char_o));
`endif
    end
  end

  final begin
    if (char_fd != 0) $fclose(char_fd);
  end

  // Trace hooks.  The golden core exposes pvr_o/w_q/retire_o directly; the
  // pipeline boundary publishes the official commit signal instead, and has no
  // PVR/W trace.  These are simulation-only diagnostics, never architectural
  // state, so the pipeline equivalents are a commit pulse and constant zeros.
`ifdef BESM6_PIPE_CORE
  wire        trace_pvr_o    = 1'b0;
  wire [23:0] trace_w        = 24'd0;
  wire        trace_retire_o = dut.u_cpu.commit_o;
`else
  wire        trace_pvr_o    = dut.u_core.pvr_o;
  wire [23:0] trace_w        = dut.u_core.w_q;
  wire        trace_retire_o = dut.u_core.retire_o;
`endif

  // Capture the half-word that PVR accepted, before K/H advances.  This is
  // the instruction that RETIRE will publish, not the next fetch address.
  always_ff @(posedge clk) begin
    if (rst) begin
      trace_pc_q <= 15'd0;
      trace_h_q <= 1'b0;
      trace_w_q <= 24'd0;
      trace_next_k_q <= 15'd0;
      trace_next_h_q <= 1'b0;
    end else if (trace_pvr_o) begin
      trace_pc_q <= k;
      trace_h_q <= h;
      trace_w_q <= h ? fetch_data[23:0] : fetch_data[47:24];
      trace_next_k_q <= h ? (k + 15'd1) : k;
      trace_next_h_q <= ~h;
    end
  end

  always @(posedge clk) begin
    if (!rst && tracezero_arg != 0 && mem_req && mem_write && mem_ready &&
        mem_addr == 15'd0) begin
      $display("ZERO_WRITE cycles=%0d retired=%0d source=%s data=%012h K=%0o H=%0d opcode=%0o EA=%0o",
               cycles, retired, dut.xc_mem_req ? "service" : "cpu", mem_wdata,
               k, h, opcode, effective_addr);
    end
    if (!rst && tracemem_arg != 0 && mem_req && mem_write &&
        (mem_addr == 15'd0 || mem_addr == 15'h1614)) begin
      $display("MEMWR addr=%0o W=%h A=%h K=%0o H=%0d EA=%0o stage=%0d",
               mem_addr, trace_w, a, k, h, effective_addr, stage);
    end
  end

`ifndef BESM6_TB_NO_MEDIA_PROBES
  // Simulation-only E71 control diagnostic.  Hierarchical references keep
  // this out of the synthesizable RTL.  Verilator hierarchical Verilation
  // cannot read symbols inside a hier_block, so that build disables these
  // TB-only probes with BESM6_TB_NO_MEDIA_PROBES.
  always @(posedge clk) begin
    if (!rst && e71diag_arg != 0 &&
        dut.u_wrapper.g_media.u_media.state_q == 4'd4 && opcode == 7'd57)
      begin
        $display("E71_DIAG ctrl=%012h start_reg=%0d end_reg=%0d start=%0o end=%0o M12=%0o M14=%0o",
                 dut.u_wrapper.g_media.u_media.ctrl_q,
                 dut.u_wrapper.g_media.u_media.e71_start_reg,
                 dut.u_wrapper.g_media.u_media.e71_end_reg,
                 dut.u_wrapper.g_media.u_media.e71_start_abs,
                 dut.u_wrapper.g_media.u_media.e71_end_abs,
                 m_flat[165 +: 15], m_flat[195 +: 15]);
        for (int j = 0; j < 8; j = j + 1)
          $display("E71_MEM addr=%0o word=%012h",
                   (dut.u_wrapper.g_media.u_media.e71_start_abs + j) & 15'h7FFF,
                   ram.mem[(dut.u_wrapper.g_media.u_media.e71_start_abs + j) & 15'h7FFF]);
      end
  end
`endif

  always @(posedge clk) begin
    if (!rst && trace_arg != 0 && trace_retire_o &&
        retired >= tracefrom_arg &&
        ((retired - tracefrom_arg) % tracestride_arg == 0)) begin
      // Wait for the register-file publish, then report the post-RETIRE state.
      #1;
      $display("TRACE ret=%0d cycles=%0d PC=%0o H=%0d W=%h nextK=%0o nextH=%0d K=%0o HH=%0d AC=%0d A=%h Y=%h R=%h C=%0o M1=%0o M14=%0o M15=%0o MFLAT=%h EA=%0o op=%0o",
               retired, cycles, trace_pc_q, trace_h_q, trace_w_q,
               trace_next_k_q, trace_next_h_q, k, h, c_active, a, y, r, c,
               m_flat[0 +: 15], m_flat[195 +: 15], m_flat[210 +: 15],
               m_flat, effective_addr, opcode);
    end
  end

  besm6_machine dut (
    .clk(clk),
    .rst(rst),
    .boot_load_i(boot_load),
    .boot_k_i(boot_k),
    .boot_h_i(boot_h),
    .clear_i(clear),
    .privileged_i(privileged),
    .phase_fetch_i(phase_fetch),
    .fetch_valid_i(fetch_valid),
    .fetch_data_i(fetch_data),
    .fault_i(fault),
    .completion_held_i(completion_held),
    .debug_cont_i(debug_cont),
    .mem_req_o(mem_req),
    .mem_write_o(mem_write),
    .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata),
    .mem_ready_i(mem_ready),
    .mem_rdata_i(mem_rdata),
    .fetch_addr_o(fetch_addr),
    .char_o(char_o),
    .char_we_o(char_we),
    .print_deferred_i(print_deferred_arg != 0),
    .print_finish_now_i(print_finish_now),
    .print_finished_o(print_finished),
    .media_config_we_i(media_config_we),
    .media_unit_i(media_unit),
    .media_tape_id_i(media_tape_id),
    .media_present_i(media_present),
    .media_writable_i(media_writable),
    .volume_query_req_o(volume_query_req),
    .volume_query_index_o(volume_query_index),
    .volume_query_ack_i(volume_query_ack),
    .volume_query_id_i(volume_query_id),
    .volume_query_present_i(volume_query_present),
    .volume_query_writable_i(volume_query_writable),
    .volume_attach_index_o(volume_attach_index),
    .volume_attach_unit_o(volume_attach_unit),
    .volume_attach_writable_o(volume_attach_writable),
    .file_req_o(file_req),
    .file_op_o(file_op),
    .file_disc_o(file_disc),
    .file_name_o(file_name),
    .file_unit_o(file_unit),
    .file_index_o(file_index),
    .file_zones_o(file_zones),
    .file_write_o(file_write),
    .file_ack_i(file_ack),
    .file_offset_i(file_offset),
    .file_error_i(file_error),
    .file_slot_i(file_slot),
    .file_slot_valid_i(file_slot_valid),
    .file_slot_zones_i(file_slot_zones),
    .release_pulse_o(release_pulse),
    .release_mask_o(release_mask),
    .attach_pulse_o(attach_pulse),
    .attach_mask_o(attach_mask),
    .media_mem_rd_req_o(media_mem_rd_req),
    .media_mem_rd_addr_o(media_mem_rd_addr),
    .media_mem_rd_ready_i(media_mem_rd_ready),
    .media_mem_rd_rdata_i(media_mem_rd_rdata),
    .media_mem_rd_error_i(media_mem_rd_error),
    .media_mem_wr_req_o(media_mem_wr_req),
    .media_mem_wr_addr_o(media_mem_wr_addr),
    .media_mem_wr_wdata_o(media_mem_wr_wdata),
    .media_mem_wr_ready_i(media_mem_wr_ready),
    .media_mem_wr_error_i(media_mem_wr_error),
    .halted_o(halted),
    .trap_o(trap),
    .unsupported_o(unsupported),
    .xc_unsupported_o(xc_unsup),
    .xc_busy_o(xc_busy),
    .ext_req_o(ext_req),
    .retired_o(retired),
    .opcode_o(opcode),
    .stage_o(stage),
    .a_o(a),
    .y_o(y),
    .r_o(r),
    .k_o(k),
    .h_o(h),
    .c_o(c),
    .c_active_o(c_active),
    .ea_o(ea),
    .effective_addr_o(effective_addr),
    .m_flat_o(m_flat)
  );

  besm6_ram ram (
    .clk(clk),
    .rst(rst),
    .req_i(mem_req),
    .write_i(mem_write),
    .addr_i(mem_addr),
    .wdata_i(mem_wdata),
    .fetch_addr_i(fetch_addr),
    .ready_o(mem_ready),
    .rdata_o(mem_rdata),
    .fetch_data_o(fetch_data)
  );

`ifdef BESM6_HYBRID_MEDIA
  // Hybrid DPI media model: the C++ model owns dense images, the volume/file
  // catalogs and the physIo clone internally, so the RTL media-memory and
  // catalog ports are unused.  Tie their responses to inert values.
  assign media_mem_rd_ready    = 1'b1;
  assign media_mem_rd_rdata    = 48'd0;
  assign media_mem_rd_error    = 1'b0;
  assign media_mem_wr_ready    = 1'b1;
  assign media_mem_wr_error    = 1'b0;
  assign volume_query_ack      = 1'b0;
  assign volume_query_id       = 48'd0;
  assign volume_query_present  = 1'b0;
  assign volume_query_writable = 1'b0;
  assign file_ack              = 1'b0;
  assign file_offset           = 29'd0;
  assign file_error            = 6'd0;
  assign file_slot             = 2'd0;
  assign file_slot_valid       = 1'b0;
  assign file_slot_zones       = 9'd288;
  assign media_rdata           = 48'd0;
`else
  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
    .rd_req_i(media_mem_rd_req),
    .rd_addr_i(media_mem_rd_addr),
    .rd_ready_o(media_mem_rd_ready),
    .rd_rdata_o(media_mem_rd_rdata),
    .rd_error_o(media_mem_rd_error),
    .wr_req_i(media_mem_wr_req),
    .wr_addr_i(media_mem_wr_addr),
    .wr_wdata_i(media_mem_wr_wdata),
    .wr_ready_o(media_mem_wr_ready),
    .wr_error_o(media_mem_wr_error),
    .media_we_i(media_we),
    .media_sel_i(media_sel),
    .media_drum_unit_i(media_unit),
    .media_addr_i({4'd0, media_addr}),
    .media_wdata_i(media_wdata),
    .media_rdata_o(media_rdata),
    .volume_query_req_i(volume_query_req),
    .volume_query_index_i(volume_query_index),
    .volume_query_ack_o(volume_query_ack),
    .volume_query_id_o(volume_query_id),
    .volume_query_present_o(volume_query_present),
    .volume_query_writable_o(volume_query_writable),
    .file_req_i(file_req),
    .file_op_i(file_op),
    .file_disc_i(file_disc),
    .file_name_i(file_name),
    .file_unit_i(file_unit),
    .file_index_i(file_index),
    .file_zones_i(file_zones),
    .file_write_i(file_write),
    .file_ack_o(file_ack),
    .file_offset_o(file_offset),
    .file_error_o(file_error),
    .file_slot_o(file_slot),
    .file_slot_valid_o(file_slot_valid),
    .file_slot_zones_o(file_slot_zones),
    .release_pulse_i(release_pulse),
    .release_mask_i(release_mask),
    .attach_pulse_i(attach_pulse),
    .attach_mask_i(attach_mask)
  );
`endif

  task automatic fail(input string why);
    errors = errors + 1;
    if (fail_reason == "")
      fail_reason = why;
  endtask

  initial begin
    boot_load = 1'b0;
    boot_k = 15'o1000;
    boot_h = 1'b0;
    clear = 1'b0;
    privileged = 1'b0;
    phase_fetch = 1'b1;
    fetch_valid = 1'b0;
    fault = 1'b0;
    completion_held = 1'b0;
    media_we = 1'b0;
    media_sel = 2'd0;
    media_addr = 15'd0;
    media_wdata = 48'd0;
    media_config_we = 1'b0;
    media_unit = 6'd24;
    media_tape_id = 48'd0;
    media_present = 1'b0;
    media_writable = 1'b1;
    cycles = 0;
    nchars = 0;
    errors = 0;
    fail_reason = "";
    expect_mode = 0;
    if (!$value$plusargs("EXPECT=%d", expect_mode))
      expect_mode = 0;
    if (!$value$plusargs("E71DIAG=%d", e71diag_arg))
      e71diag_arg = 0;

    bootk_arg = 15'o1000;
    if ($value$plusargs("BOOTK=%d", bootk_arg))
      boot_k = bootk_arg[14:0];
    else
      boot_k = 15'o1000;
    boot_h = 1'b0;
    if ($value$plusargs("BOOTH=%d", bootk_arg))
      boot_h = bootk_arg[0];
    debug_cont = 15'd0;
    if ($value$plusargs("DEBUGCONT=%d", debug_cont_arg))
      debug_cont = debug_cont_arg[14:0];

    interactive_arg = 0;
    if (!$value$plusargs("INTERACTIVE=%d", interactive_arg))
      interactive_arg = 0;

    boot_max = 20000;
    maxc_given = $value$plusargs("MAXC=%d", boot_max);
    if (maxc_given == 0)
      boot_max = (expect_mode == 3) ? 500000 : 20000;
    // An interactive game session must not stop at the short batch default.
    // +MAXC=0 means unlimited; the C++ window loop ends the run on close.
    if (interactive_arg != 0 && maxc_given == 0)
      boot_max = 2_000_000_000;
    maxret_arg = 0;
    if (!$value$plusargs("MAXRET=%d", maxret_arg))
      maxret_arg = 0;
    trace_arg = 0;
    if (!$value$plusargs("TRACE=%d", trace_arg))
      trace_arg = 0;
    tracefrom_arg = 0;
    if (!$value$plusargs("TRACEFROM=%d", tracefrom_arg))
      tracefrom_arg = 0;
    tracestride_arg = 1;
    if (!$value$plusargs("TRACESTRIDE=%d", tracestride_arg))
      tracestride_arg = 1;
    if (tracestride_arg < 1)
      tracestride_arg = 1;
    tracemem_arg = 0;
    if (!$value$plusargs("TRACEMEM=%d", tracemem_arg))
      tracemem_arg = 0;
    tracezero_arg = 0;
    if (!$value$plusargs("TRACEZERO=%d", tracezero_arg))
      tracezero_arg = 0;
    print_deferred_arg = 0;
    if (!$value$plusargs("PRINT_DEFERRED=%d", print_deferred_arg))
      print_deferred_arg = 0;
    print_finish_now = 1'b0;

    dumpmem = "";
    if (!$value$plusargs("DUMPMEM=%s", dumpmem))
      dumpmem = "";
    char_fd = 0;
    char_path = "";
    if ($value$plusargs("CHAROUT=%s", char_path))
      char_fd = $fopen(char_path, "w");

    repeat (3) @(posedge clk);
    rst = 1'b0;

`ifdef BESM6_HYBRID_MEDIA
    hybrid_media_config();
`endif

    boot_load = 1'b1;
    @(posedge clk);
    boot_load = 1'b0;
    fetch_valid = 1'b1;

    while (!halted && !trap && !unsupported &&
           (boot_max == 0 || cycles < boot_max) &&
           (maxret_arg == 0 || retired < maxret_arg)) begin
      @(posedge clk);
      cycles = cycles + 1;
    end

    #1;
    if (print_deferred_arg != 0 && halted) begin
      print_guard = 0;
      while (xc_busy && print_guard < 10000) begin
        @(negedge clk);
        print_guard = print_guard + 1;
      end
      if (xc_busy) begin
        $fatal(1, "MACHINE_TB FAIL deferred print wrapper busy");
      end
      @(negedge clk); print_finish_now = 1'b1;
      @(negedge clk); print_finish_now = 1'b0;
      print_guard = 0;
      while (!print_finished && print_guard < 10000) begin
        @(negedge clk);
        print_guard = print_guard + 1;
      end
      if (!print_finished) begin
        $fatal(1, "MACHINE_TB FAIL deferred print finish timeout");
      end
    end
    if (maxret_arg > 0) begin
      $display("RETIRE_STOP cycles=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o MFLAT=%h trap=%0d unsupported=%0d xc_unsupported=%0d",
               cycles, retired, k, h, a, y, r, c, m_flat[195 +: 15], m_flat,
               trap, unsupported, xc_unsup);
      if (dumpmem != "")
        $writememh(dumpmem, ram.mem);
      $finish;
    end
    // ----- Dhrystone attempt: report the first blocker, never a false pass ---
    if (expect_mode == 3) begin
      $write("DHRYSTONE_CHARS n=%0d", nchars);
      for (int i = 0; i < nchars && i < 256; i = i + 1)
        $write(" %02x", chars[i]);
      $write("\n");
      if (halted) begin
        $display("DHRYSTONE_HALT cycles=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o MFLAT=%h trap=%0d unsupported=%0d xc_unsupported=%0d",
                 cycles, retired, k, h, a, y, r, c, m_flat[195 +: 15], m_flat,
                 trap, unsupported, xc_unsup);
        if (dumpmem != "")
          $writememh(dumpmem, ram.mem);
      end else if (trap || unsupported || xc_unsup) begin
        // K/H normally points at the next half while the owning instruction is
        // still in COMPLETE, so report the previous half as the blocked one.
        if (h) begin
          prev_word  = ram.mem[k];
          block_half = prev_word[47:24];
        end else begin
          prev_word  = ram.mem[(k - 15'd1) & 15'h7FFF];
          block_half = prev_word[23:0];
        end
        $display("DHRYSTONE_BLOCKER cycles=%0d retired=%0d K=%0o H=%0d opcode=%0o EA=%0o block_half=%h prev_word=%h M1=%0o trap=%0d unsupported=%0d xc_unsupported=%0d stage=%0d xc_busy=%0d",
                 cycles, retired, k, h, opcode, effective_addr,
                 block_half, prev_word, m_flat[0 +: 15],
                 trap, unsupported, xc_unsup, stage, xc_busy);
`ifndef BESM6_TB_NO_MEDIA_PROBES
        if (opcode == 7'd56)
          $display("E70_DIAG ctrl=%012h unit=%0d valid=%0d unsup=%0d present=%0d mounted=%0d disk_unit=%0d writable=%0d mapped=%0d threshold=%0d",
                   dut.u_wrapper.g_media.u_media.ctrl_q, dut.u_wrapper.g_media.u_media.ctrl_unit,
                   dut.u_wrapper.g_media.u_media.c_valid, dut.u_wrapper.g_media.u_media.c_unsup,
                   dut.u_wrapper.g_media.u_media.present_q, dut.u_wrapper.g_media.u_media.mounted_q,
                   dut.u_wrapper.g_media.u_media.disk_unit_q, dut.u_wrapper.g_media.u_media.writable_q,
                   dut.u_wrapper.g_media.u_media.mapped_valid_q, dut.u_wrapper.g_media.u_media.mapped_drum_q);
        if (opcode == 7'd47)
          $display("E57_DIAG ea=%0o requested_id=%012h requested_unit=%0d disk_unit=%0d attach_slot=%0d attach_unit=%0d unit_valid=%h image_id=%012h writable=%0d",
                   dut.u_wrapper.g_media.u_media.ea_q, dut.u_wrapper.g_media.u_media.a_in_q,
                   dut.u_wrapper.g_media.u_media.e57_m13_unit,
                   dut.u_wrapper.g_media.u_media.disk_unit_q,
                   volume_attach_index, volume_attach_unit,
                   (dut.u_wrapper.g_media.u_media.disk_unit_q >= 6'd24 &&
                    dut.u_wrapper.g_media.u_media.disk_unit_q <= 6'd39),
                   dut.u_wrapper.g_media.u_media.tape_id_q,
                   dut.u_wrapper.g_media.u_media.writable_q);
`endif
        if (dumpmem != "")
          $writememh(dumpmem, ram.mem);
        $display("DHRYSTONE_RESULT blocked-no-pass-claim");
      end else begin
        $display("DHRYSTONE_TIMEOUT cycles=%0d retired=%0d K=%0o H=%0d A=%h trap=%0d unsupported=%0d xc_unsupported=%0d",
                 cycles, retired, k, h, a, trap, unsupported, xc_unsup);
        $display("DHRYSTONE_RESULT timeout-no-pass-claim");
      end
      $finish;
    end

    // ----- fixed short fixtures -------------------------------------------
    if (!halted) begin
      $display("MACHINE_TB FAIL blocker cycles=%0d stage=%0d K=%0o H=%0d opcode=%0o EA=%0o trap=%0d unsupported=%0d",
               cycles, stage, k, h, opcode, effective_addr, trap, unsupported);
      $fatal(1, "machine did not halt");
    end

    if (expect_mode == 1) begin
      // hello.mem: GOST "HI" then the print service end-of-line marker.
      if (nchars != 3) fail("hello char count");
      if (nchars > 0 && chars[0] !== 8'h2D) fail("hello char0 != H");
      if (nchars > 1 && chars[1] !== 8'h42) fail("hello char1 != I");
      if (nchars > 2 && chars[2] !== 8'hFE) fail("hello char2 != EOL");
      if (k !== 15'o1001 || h !== 1'b1) fail("hello K/H");
      if (retired !== 64'd2) fail("hello retired");
      if (a !== 48'd0) fail("hello A");
    end else if (expect_mode == 2) begin
      // smoke.mem: XTA 0; ATX 1; STOP.
      if (nchars != 0) fail("smoke unexpected chars");
      if (a !== 48'h123456789ABC) fail("smoke A");
      if (ram.mem[1] !== 48'h123456789ABC) fail("smoke MEM1");
      if (k !== 15'o1001 || h !== 1'b1) fail("smoke K/H");
      if (retired !== 64'd3) fail("smoke retired");
    end

    if (trap) fail("machine trap");
    if (unsupported) fail("cpu unsupported");
    if (xc_unsup) fail("wrapper unsupported");

    if (dumpmem != "")
      $writememh(dumpmem, ram.mem);

    $write("MACHINE_CHARS n=%0d", nchars);
    for (int i = 0; i < nchars && i < 256; i = i + 1)
      $write(" %02x", chars[i]);
    $write("\n");
    $display("MACHINE_HALT cycles=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o trap=%0d unsupported=%0d xc_unsupported=%0d",
             cycles, retired, k, h, a, y, r, c, m_flat[195 +: 15],
             trap, unsupported, xc_unsup);

    if (errors == 0) begin
      $display("MACHINE_TB PASS expect=%0d", expect_mode);
      $finish;
    end else begin
      $fatal(1, "MACHINE_TB FAIL expect=%0d errors=%0d first=%s",
             expect_mode, errors, fail_reason);
    end
  end
endmodule

`endif  // BESM6_MACHINE_TB_SV
