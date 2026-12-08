// besm6_soc_monsys_top -- MONSYS cold-boot wrapper around the proven SoC top.
//
// This is a NEW file.  It does not modify besm6_soc_complete_top, the CPU,
// the hosted wrapper or any existing service block.  It reuses
// besm6_soc_complete_top as the single integrated SoC and only adds the
// board-level MONSYS attachments that the complete top deliberately leaves
// external:
//
//   * a one-shot media attach after reset: disk unit 24, an image present,
//     writable scratch copy.  The image itself is still external, exactly as
//     besm6_media requires; a testbench or board media controller drives the
//     21-bit media memory port and the disk/drum contents.
//   * a stable UART RX idle level and a tied-off refresh/CSR boundary so a
//     directed cold-boot harness does not have to enumerate every optional
//     complete-top port.
//
// The reset path is the internal ROM copy of besm6_soc_complete_top.  The
// new wrapper never preloads the 21 bootstrap words into SRAM: the CPU is
// held while the internal ROM copy writes them through the service bus, then
// released at the ROM reset vector K=1032 (octal 2010), H=0.
//
// Scope: functional RTL/SoC integration only.  There are no simulation
// constructs here (no initial block, no system tasks, no DPI and no file
// I/O).  Reaching a loader PC is not an OS-boot claim; the directed
// testbench records the exact proof boundary.
`ifndef BESM6_SOC_MONSYS_TOP_SV
`define BESM6_SOC_MONSYS_TOP_SV

module besm6_soc_monsys_top #(
  // MONSYS is mounted on disk unit 24 in the C# reference.
  parameter logic [5:0] MONSYS_DISK_UNIT = 6'd24,
  // Leave the internal ROM copy a few cycles to settle after reset before the
  // device-side media attach pulse.  This only configures the medium; it does
  // not touch guest memory.
  parameter integer unsigned ATTACH_DELAY = 8
) (
  input  logic        clk,
  input  logic        rst,

  // Machine/CPU control.
  input  logic        clear_i = 1'b0,
  input  logic        privileged_i = 1'b0,

  // Native (0) / hosted (1) extracode profile and the 80-bit service-present
  // bitmap.  Defaults are the legacy hosted/all-present configuration, so the
  // existing MONSYS hosted cold-boot/job path is unchanged.  Native mode is a
  // dispatch gate only: it sends supported extracodes to the guest vector
  // 0x140+opcode; it is not an OS-boot claim.
  input  logic        profile_hosted_i = 1'b1,
  input  logic [79:0] service_present_i = {80{1'b1}},
  // Hardware-backed device map (bit N = canonical opcode N).  Zero keeps the
  // pure guest-vector native policy.  A native MONSYS machine sets the device
  // bits (E57/E64/E70/E71) so disk/drum/print/terminal are real hardware and
  // E70 no longer traps to vector 0x140+70 (octal 0o570).
  input  logic [79:0] native_hw_service_mask_i = 80'd0,
  // Runtime E50..E56 sub-op mask hook (see besm6_soc_complete_top).  Reset is
  // the wrapper build mask; default no-write keeps existing machines intact.
  input  logic [5:0]  math_hw_mask_i = 6'h3F,
  input  logic        math_hw_mask_we_i = 1'b0,
  output logic [5:0]  math_hw_mask_o,
  output logic        profile_hosted_o,
  output logic [79:0] service_present_o,

  // Native supervisor return ABI observability (C# SupervisorControl).  These
  // are observations only; the profile defaults and hosted data path are
  // unchanged.
  output logic        sup_privileged_o,
  output logic        sup_saved_privileged_o,
  output logic [1:0]  sup_mode_o,
  output logic [14:0] sup_saved_flags_o,
  output logic [14:0] sup_m26_o,
  output logic [14:0] sup_m27_o,
  output logic [14:0] sup_status_o,
  output logic        sup_ret_o,

  // External direct-entry boot (used only when boot_enable_i=0).  The default
  // leaves the CPU at the reset K=0/H=0 position, preserving every existing
  // instantiation.  A directed native test holds boot_load_i high while it
  // programs the MMU, then releases the CPU at boot_k_i/boot_h_i.
  input  logic        boot_load_i = 1'b0,
  input  logic [14:0] boot_k_i = 15'd0,
  input  logic        boot_h_i = 1'b0,

  // MMU controls.  Defaults preserve the legacy bypass=1/hosted slice; a
  // directed test can select identity-mapped pages for a native guest handler.
  input  logic        mmu_bypass_i = 1'b1,
  input  logic        mmu_supervisor_i = 1'b0,
  input  logic        mmu_csr_we_i = 1'b0,
  input  logic [5:0]  mmu_csr_addr_i = 6'd0,
  input  logic [12:0] mmu_csr_wdata_i = 13'd0,
  input  logic        mmu_rom_en_i = 1'b0,
  input  logic [5:0]  mmu_rom_base_i = 6'd0,
  input  logic [5:0]  mmu_rom_end_i = 6'd0,
  output logic [14:0] mmu_fetch_paddr_o,
  output logic [14:0] mmu_data_paddr_o,
  output logic        mmu_fetch_fault_o,
  output logic        mmu_data_fault_o,
  output logic        mmu_fault_o,

  // Internal cold boot (ROM copy + reset vector).  boot_enable_i=1 is the
  // normal MONSYS path.
  input  logic        boot_enable_i = 1'b1,
  output logic        boot_done_o,
  output logic        boot_error_o,
  output logic        boot_copy_busy_o,
  output logic        boot_copy_done_o,
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,
  output logic        boot_overlay_en_o,
  output logic        service_boot_mode_o,

  // Single-port SRAM adapter (the testbench/board supplies the 32Kx48 RAM).
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [14:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // External media image memory (drives besm6_media_mem_sim or a board
  // controller).  Unit 24 is attached by this wrapper after reset.
  output logic        media_mem_rd_req_o,
  output logic [20:0] media_mem_rd_addr_o,
  input  logic        media_mem_rd_ready_i = 1'b1,
  input  logic [47:0] media_mem_rd_rdata_i = 48'd0,
  input  logic        media_mem_rd_error_i = 1'b0,
  output logic        media_mem_wr_req_o,
  output logic [20:0] media_mem_wr_addr_o,
  output logic [47:0] media_mem_wr_wdata_o,
  input  logic        media_mem_wr_ready_i = 1'b1,
  input  logic        media_mem_wr_error_i = 1'b0,

  // E57 dynamic volume catalog (same contract as besm6_soc_complete_top).
  // E57 ASSIGN must be able to attach a job/library tape, not just the
  // preconfigured MONSYS disk.
  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  input  logic        volume_query_ack_i = 1'b0,
  input  logic [47:0] volume_query_id_i = 48'd0,
  input  logic        volume_query_present_i = 1'b0,
  input  logic        volume_query_writable_i = 1'b0,
  output logic [1:0]  volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,

  // External E57 file catalog.
  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,
  input  logic        file_ack_i = 1'b0,
  input  logic [28:0] file_offset_i = 29'd0,
  input  logic [5:0]  file_error_i = 6'd0,
  input  logic [1:0]  file_slot_i = 2'd0,
  input  logic        file_slot_valid_i = 1'b0,
  input  logic [8:0]  file_slot_zones_i = 9'd288,
  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,
  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [1:0]  attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,

  // GOST/terminal character stream from *64/*71.
  output logic [7:0]  char_o,
  output logic        char_we_o,

  // Extracode route observability: which route the wrapper took for the
  // current/last request.  Native dispatch selects xc_vector_valid_o; the
  // hosted default selects xc_service_o; neither is asserted for a trap.
  output logic        xc_service_o,
  output logic        xc_vector_valid_o,
  output logic [8:0]  xc_vector_o,

  // Commit / terminal / architectural observability needed for a loader trace.
  output logic        commit_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic        valid_o,
  output logic        hold_o,
  output logic [63:0] retired_o,
  output logic [6:0]  opcode_o,
  output logic [1:0]  stage_o,
  output logic [47:0] a_o,
  output logic [47:0] y_o,
  output logic [5:0]  r_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic [14:0] ea_o,
  output logic [14:0] effective_addr_o,
  output logic [224:0] m_flat_o
);
  // Device-side media attachment.  The complete top exposes a configuration
  // port rather than owning an image.  Pulse it once after reset so the disk
  // is present before the CPU leaves the boot hold.
  logic        media_config_we;
  logic [3:0]  attach_q;
  logic        print_finish_sent_q;
  logic        print_finish_req;

  // Match the C# hosted runner on a committed STOP: preserve the E64 line
  // buffer between calls, then flush it once. Combinational trap/unsupported
  // signals are not a safe indication that the wrapper has become idle.
  assign print_finish_req = halt_o && !print_finish_sent_q;
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      print_finish_sent_q <= 1'b0;
    else if (clear_i)
      print_finish_sent_q <= 1'b0;
    else if (print_finish_req)
      print_finish_sent_q <= 1'b1;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      attach_q        <= 4'd0;
      media_config_we <= 1'b0;
    end else begin
      media_config_we <= 1'b0;
      if (attach_q < ATTACH_DELAY[3:0]) begin
        attach_q <= attach_q + 4'd1;
      end else if (attach_q == ATTACH_DELAY[3:0]) begin
        media_config_we <= 1'b1;
        attach_q        <= attach_q + 4'd1;
      end
    end
  end

  // The complete top's optional service/refresh/CSR/system-bus ports are
  // either defaulted in its declaration or tied here.  Guest MMIO is still a
  // future item in that block; this wrapper does not invent one.
  logic        refresh_ack_unused;
  logic        sys_ready_unused;
  logic [47:0] sys_rdata_unused;
  logic        sys_error_unused;
  logic        uart_tx_unused;
  logic        irq_ack_unused;
  logic [7:0]  irq_pending_unused;
  logic [2:0]  irq_index_unused;
  logic        irq_valid_unused;
  logic [8:0]  irq_vector_unused;
  logic        irq_supervisor_unused;
  logic [14:0] irq_return_k_unused;
  logic        irq_return_h_unused;
  logic        periph_irq_unused;
  logic [8:0]  periph_irq_vector_unused;
  logic [3:0]  periph_sel_unused;
  logic        periph_busy_unused;
  logic        sup_xc_vector_valid_unused;
  logic [8:0]  sup_xc_vector_unused;
  logic        sup_service_select_unused;
  logic        sup_xc_trap_unused;
  logic [2:0]  sup_fault_count_unused;
  logic        sup_fault_overflow_unused;
  logic [3:0]  sup_fault_last_code_unused;
  logic [23:0] mmu_fetch_sys_addr_unused;
  logic [2:0]  mmu_fetch_fault_code_unused;
  logic [23:0] mmu_data_sys_addr_unused;
  logic [2:0]  mmu_data_fault_code_unused;
  logic [2:0]  mmu_fault_code_unused;
  logic        mmu_last_fault_unused;
  logic [2:0]  mmu_last_fault_code_unused;
  logic        mmu_fetch_active_unused;
  logic        mmu_data_active_unused;
  logic        mmu_active_unused;
  logic        print_finished_unused;
  logic        dbg_arm_valid_unused;
  logic [14:0] dbg_arm_xfer_unused;
  logic [1:0]  dbg_arm_mode_unused;
  logic [14:0] dbg_arm_watch_unused;
  logic [14:0] dbg_arm_cont_unused;
  logic        dbg_arm_print_unused;
  logic [14:0] dbg_prev_abort_unused;
  logic        dbg_fetch_armed_unused;
  logic        dbg_mem_armed_unused;
  logic [1:0]  dbg_mode_unused;
  logic [14:0] dbg_watch_addr_unused;
  logic        dbg_hit_unused;
  logic [14:0] dbg_hit_cont_unused;
  logic        xc_req_unused;
  logic [6:0]  xc_opcode_unused;
  logic [14:0] xc_ea_unused;
  logic [14:0] xc_m14_unused;
  logic [47:0] xc_a_unused;
  logic [5:0]  xc_r_unused;
  logic [14:0] xc_return_k_unused;
  logic        xc_return_h_unused;
  logic        xc_supervisor_unused;
  logic        xc_privileged_unused;
  logic [8:0]  page_index_unused;
  logic        page_fault_unused;
  logic        write_error_unused;

  besm6_soc_complete_top u_soc (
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
    .boot_ov_hit_o(),
    .boot_ov_rdata_o(),
    .service_boot_mode_o(service_boot_mode_o),

    .refresh_req_i(1'b0),
    .refresh_ack_o(refresh_ack_unused),

    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),

    .dram_refresh_busy_i(1'b0),
    .page_index_o(page_index_unused),
    .page_fault_o(page_fault_unused),
    .write_error_o(write_error_unused),

    .sys_req_i(1'b0),
    .sys_write_i(1'b0),
    .sys_addr_i(24'd0),
    .sys_wdata_i(48'd0),
    .sys_be_i(6'd0),
    .sys_size_i(2'd0),
    .sys_ready_o(sys_ready_unused),
    .sys_rdata_o(sys_rdata_unused),
    .sys_error_o(sys_error_unused),

    .uart_tx_o(uart_tx_unused),
    .uart_rx_i(1'b1),

    .irq_mask_i(8'hFF),
    .irq_ack_o(irq_ack_unused),
    .irq_pending_o(irq_pending_unused),
    .irq_index_o(irq_index_unused),
    .irq_valid_o(irq_valid_unused),
    .irq_vector_o(irq_vector_unused),
    .irq_supervisor_o(irq_supervisor_unused),
    .irq_return_k_o(irq_return_k_unused),
    .irq_return_h_o(irq_return_h_unused),
    .periph_irq_o(periph_irq_unused),
    .periph_irq_vector_o(periph_irq_vector_unused),
    .periph_sel_o(periph_sel_unused),
    .periph_busy_o(periph_busy_unused),

    .sup_profile_hosted_i(profile_hosted_i),
    .sup_service_present_i(service_present_i),
    .sup_profile_hosted_o(profile_hosted_o),
    .sup_privileged_o(sup_privileged_o),
    .sup_saved_privileged_o(sup_saved_privileged_o),
    .sup_mode_o(sup_mode_o),
    .sup_saved_flags_o(sup_saved_flags_o),
    .sup_m26_o(sup_m26_o),
    .sup_m27_o(sup_m27_o),
    .sup_status_o(sup_status_o),
    .sup_ret_o(sup_ret_o),
    .sup_xc_vector_valid_o(sup_xc_vector_valid_unused),
    .sup_xc_vector_o(sup_xc_vector_unused),
    .sup_service_select_o(sup_service_select_unused),
    .sup_xc_trap_o(sup_xc_trap_unused),
    .sup_service_present_o(service_present_o),
    .sup_fault_count_o(sup_fault_count_unused),
    .sup_fault_overflow_o(sup_fault_overflow_unused),
    .sup_fault_last_code_o(sup_fault_last_code_unused),

    .mmu_bypass_i(mmu_bypass_i),
    .mmu_supervisor_i(mmu_supervisor_i),
    .mmu_csr_we_i(mmu_csr_we_i),
    .mmu_csr_addr_i(mmu_csr_addr_i),
    .mmu_csr_wdata_i(mmu_csr_wdata_i),
    .mmu_rom_en_i(mmu_rom_en_i),
    .mmu_rom_base_i(mmu_rom_base_i),
    .mmu_rom_end_i(mmu_rom_end_i),
    .mmu_fetch_paddr_o(mmu_fetch_paddr_o),
    .mmu_fetch_sys_addr_o(mmu_fetch_sys_addr_unused),
    .mmu_fetch_fault_o(mmu_fetch_fault_o),
    .mmu_fetch_fault_code_o(mmu_fetch_fault_code_unused),
    .mmu_data_paddr_o(mmu_data_paddr_o),
    .mmu_data_sys_addr_o(mmu_data_sys_addr_unused),
    .mmu_data_fault_o(mmu_data_fault_o),
    .mmu_data_fault_code_o(mmu_data_fault_code_unused),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_code_o(mmu_fault_code_unused),
    .mmu_last_fault_o(mmu_last_fault_unused),
    .mmu_last_fault_code_o(mmu_last_fault_code_unused),
    .mmu_fetch_active_o(mmu_fetch_active_unused),
    .mmu_data_active_o(mmu_data_active_unused),
    .mmu_active_o(mmu_active_unused),

    .profile_hosted_i(profile_hosted_i),
    .service_present_i(service_present_i),
    .hardware_service_mask_i(native_hw_service_mask_i),
    .math_hw_mask_i(math_hw_mask_i),
    .math_hw_mask_we_i(math_hw_mask_we_i),
    .math_hw_mask_o(math_hw_mask_o),
    .print_deferred_i(1'b1),
    .print_finish_now_i(print_finish_req),
    .print_finished_o(print_finished_unused),

    .char_o(char_o),
    .char_we_o(char_we_o),

    .media_config_we_i(media_config_we),
    .media_unit_i(MONSYS_DISK_UNIT),
    .media_tape_id_i(48'd0),
    .media_present_i(1'b1),
    .media_writable_i(1'b1),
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

    .volume_query_req_o(volume_query_req_o),
    .volume_query_index_o(volume_query_index_o),
    .volume_query_ack_i(volume_query_ack_i),
    .volume_query_id_i(volume_query_id_i),
    .volume_query_present_i(volume_query_present_i),
    .volume_query_writable_i(volume_query_writable_i),
    .volume_attach_index_o(volume_attach_index_o),
    .volume_attach_unit_o(volume_attach_unit_o),
    .volume_attach_writable_o(volume_attach_writable_o),
    .file_req_o(file_req_o),
    .file_op_o(file_op_o),
    .file_disc_o(file_disc_o),
    .file_name_o(file_name_o),
    .file_unit_o(file_unit_o),
    .file_index_o(file_index_o),
    .file_zones_o(file_zones_o),
    .file_write_o(file_write_o),
    .file_ack_i(file_ack_i),
    .file_offset_i(file_offset_i),
    .file_error_i(file_error_i),
    .file_slot_i(file_slot_i),
    .file_slot_valid_i(file_slot_valid_i),
    .file_slot_zones_i(file_slot_zones_i),
    .release_pulse_o(release_pulse_o),
    .release_mask_o(release_mask_o),
    .attach_pulse_o(attach_pulse_o),
    .attach_mask_o(attach_mask_o),
    .attach_unit_o(attach_unit_o),
    .attach_slot_o(attach_slot_o),
    .attach_writable_o(attach_writable_o),
    .attach_kind_o(attach_kind_o),
    .attach_zero_o(attach_zero_o),

    .dbg_arm_valid_o(dbg_arm_valid_unused),
    .dbg_arm_xfer_o(dbg_arm_xfer_unused),
    .dbg_arm_mode_o(dbg_arm_mode_unused),
    .dbg_arm_watch_o(dbg_arm_watch_unused),
    .dbg_arm_cont_o(dbg_arm_cont_unused),
    .dbg_arm_print_o(dbg_arm_print_unused),
    .dbg_prev_abort_o(dbg_prev_abort_unused),
    .dbg_fetch_armed_o(dbg_fetch_armed_unused),
    .dbg_mem_armed_o(dbg_mem_armed_unused),
    .dbg_mode_o(dbg_mode_unused),
    .dbg_watch_addr_o(dbg_watch_addr_unused),
    .dbg_hit_o(dbg_hit_unused),
    .dbg_hit_cont_o(dbg_hit_cont_unused),

    .xc_req_o(xc_req_unused),
    .xc_opcode_o(xc_opcode_unused),
    .xc_ea_o(xc_ea_unused),
    .xc_m14_o(xc_m14_unused),
    .xc_a_o(xc_a_unused),
    .xc_r_o(xc_r_unused),
    .xc_return_k_o(xc_return_k_unused),
    .xc_return_h_o(xc_return_h_unused),
    .xc_supervisor_o(xc_supervisor_unused),
    .xc_privileged_o(xc_privileged_unused),
    .xc_service_o(xc_service_o),
    .xc_vector_valid_o(xc_vector_valid_o),
    .xc_vector_o(xc_vector_o),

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

endmodule

`endif  // BESM6_SOC_MONSYS_TOP_SV
