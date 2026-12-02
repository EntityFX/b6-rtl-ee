// besm6_soc_dram_top -- SoC slice with the DRAM controller attached.
//
// The CPU/bus/memory-controller slice is identical to besm6_soc_top.  Its
// single-port SRAM adapter is connected to besm6_dram_ctrl's CPU port, and the
// DRAM pins are exposed for an external device model or a real DRAM.
//
// This is a functional integration top, not a JEDEC-complete memory subsystem:
// the controller supplies closed-row ACT/READ/WRITE/PRE timing and refresh; it
// does not provide ECC, bank interleaving, termination or electrical signoff.
`ifndef BESM6_SOC_DRAM_TOP_SV
`define BESM6_SOC_DRAM_TOP_SV

module besm6_soc_dram_top (
  input  logic        clk,
  input  logic        rst,

  // Machine/CPU control.
  input  logic        clear_i,
  input  logic        privileged_i,
  input  logic        boot_load_i,
  input  logic [14:0] boot_k_i,
  input  logic        boot_h_i,

  // Bootstrap ROM overlay/copy hooks.
  input  logic        boot_overlay_en_i,
  input  logic        boot_copy_start_i,
  output logic        boot_copy_busy_o,
  output logic        boot_copy_done_o,
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,
  output logic        boot_ov_hit_o,
  output logic [47:0] boot_ov_rdata_o,

  // Bus refresh hook (separate from the DRAM controller's own refresh).
  input  logic        bus_refresh_req_i,
  output logic        bus_refresh_ack_o,

  // Future DMA/peripheral bus master.
  input  logic        service_req_i,
  input  logic        service_write_i,
  input  logic [23:0] service_addr_i,
  input  logic [47:0] service_wdata_i,
  input  logic [5:0]  service_be_i,
  input  logic [1:0]  service_size_i,
  output logic        service_ready_o,
  output logic [47:0] service_rdata_o,
  output logic        service_error_o,

  // Extracode / supervisor boundary.
  output logic        xc_req_o,
  output logic [6:0]  xc_opcode_o,
  output logic [14:0] xc_ea_o,
  output logic [14:0] xc_m14_o,
  output logic [47:0] xc_a_o,
  output logic [5:0]  xc_r_o,
  output logic [14:0] xc_return_k_o,
  output logic        xc_return_h_o,
  output logic        xc_supervisor_o,
  output logic        xc_privileged_o,
  input  logic        xc_done_i,
  input  logic [47:0] xc_a_i,
  input  logic        xc_a_we_i,
  input  logic [5:0]  xc_r_i,
  input  logic        xc_r_we_i,
  input  logic        xc_halt_i,
  input  logic        xc_trap_i,
  input  logic        xc_unsupported_i,
  input  logic        xc_vector_i,

  // E67 debug-watch arm/observe.
  input  logic        dbg_arm_valid_i,
  input  logic [14:0] dbg_arm_xfer_i,
  input  logic [1:0]  dbg_arm_mode_i,
  input  logic [14:0] dbg_arm_watch_i,
  input  logic [14:0] dbg_arm_cont_i,
  output logic [14:0] dbg_prev_abort_o,
  output logic        dbg_fetch_armed_o,
  output logic        dbg_mem_armed_o,
  output logic [1:0]  dbg_mode_o,
  output logic [14:0] dbg_watch_addr_o,
  output logic        dbg_hit_o,
  output logic [14:0] dbg_hit_cont_o,

  // Commit / terminal / architectural observability.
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
  output logic [224:0] m_flat_o,

  // Memory-controller status hooks.
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // DRAM controller CSR.
  input  logic        csr_we_i,
  input  logic [3:0]  csr_addr_i,
  input  logic [15:0] csr_wdata_i,
  output logic [15:0] csr_rdata_o,

  // DRAM device pins.
  output logic        dram_cs_n,
  output logic        dram_ras_n,
  output logic        dram_cas_n,
  output logic        dram_we_n,
  output logic [1:0]  dram_ba,
  output logic [13:0] dram_a,
  output logic [47:0] dram_dq_o,
  input  logic [47:0] dram_dq_i,
  output logic [5:0]  dram_dqm,
  input  logic        dram_rdy_i,

  // DRAM controller observability.
  output logic        dram_refresh_active_o,
  output logic        dram_refresh_pending_o,
  output logic [7:0]  dram_refresh_row_o,
  output logic [15:0] dram_refresh_count_o,
  output logic [15:0] dram_dma_starve_o,
  output logic        dram_dma_starved_o
);
  // SoC SRAM-adapter side connected to the DRAM controller CPU port.
  logic        bridge_req;
  logic        bridge_write;
  logic [14:0] bridge_addr;
  logic [47:0] bridge_wdata;
  logic [5:0]  bridge_be;
  logic        bridge_ready;
  logic [47:0] bridge_rdata;
  logic        bridge_error;

  logic [14:0] unused_dma_addr;
  logic [47:0] unused_dma_wdata;
  logic        unused_dma_ready;
  logic [47:0] unused_dma_rdata;
  logic        unused_dma_error;

  besm6_soc_top u_soc (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .boot_overlay_en_i(boot_overlay_en_i),
    .boot_copy_start_i(boot_copy_start_i),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),
    .refresh_req_i(bus_refresh_req_i),
    .refresh_ack_o(bus_refresh_ack_o),
    .service_req_i(service_req_i),
    .service_write_i(service_write_i),
    .service_addr_i(service_addr_i),
    .service_wdata_i(service_wdata_i),
    .service_be_i(service_be_i),
    .service_size_i(service_size_i),
    .service_ready_o(service_ready_o),
    .service_rdata_o(service_rdata_o),
    .service_error_o(service_error_o),
    .sram_req_o(bridge_req),
    .sram_write_o(bridge_write),
    .sram_addr_o(bridge_addr),
    .sram_wdata_o(bridge_wdata),
    .sram_be_o(bridge_be),
    .sram_ready_i(bridge_ready),
    .sram_rdata_i(bridge_rdata),
    .sram_error_i(bridge_error),
    .dram_refresh_busy_i(dram_refresh_active_o),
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
    // IRQ/supervisor/MMU CSRs are not part of this DRAM bring-up slice.
    .irq_src_i(8'd0),
    .irq_mask_i(8'd0),
    .irq_vector_base_i(9'd0),
    .irq_ack_o(),
    .irq_pending_o(),
    .irq_index_o(),
    .irq_valid_o(),
    .irq_vector_o(),
    .irq_supervisor_o(),
    .irq_return_k_o(),
    .irq_return_h_o(),
    .sup_profile_hosted_i(1'b1),
    .sup_service_present_i(80'd0),
    .sup_profile_hosted_o(),
    .sup_privileged_o(),
    .sup_saved_privileged_o(),
    .sup_xc_vector_valid_o(),
    .sup_xc_vector_o(),
    .sup_service_select_o(),
    .sup_xc_trap_o(),
    .sup_service_present_o(),
    .sup_fault_count_o(),
    .sup_fault_overflow_o(),
    .sup_fault_last_code_o(),
    .mmu_bypass_i(1'b1),
    .mmu_csr_we_i(1'b0),
    .mmu_csr_addr_i(6'd0),
    .mmu_csr_wdata_i(13'd0),
    .mmu_rom_en_i(1'b0),
    .mmu_rom_base_i(6'd0),
    .mmu_rom_end_i(6'd0),
    .mmu_paddr_o(),
    .mmu_sys_addr_o(),
    .mmu_fault_o(),
    .mmu_fault_code_o(),
    .mmu_active_o(),
    .dbg_arm_valid_i(dbg_arm_valid_i),
    .dbg_arm_xfer_i(dbg_arm_xfer_i),
    .dbg_arm_mode_i(dbg_arm_mode_i),
    .dbg_arm_watch_i(dbg_arm_watch_i),
    .dbg_arm_cont_i(dbg_arm_cont_i),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o),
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

  besm6_dram_ctrl u_dram (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .csr_we_i(csr_we_i),
    .csr_addr_i(csr_addr_i),
    .csr_wdata_i(csr_wdata_i),
    .csr_rdata_o(csr_rdata_o),
    .cpu_req_i(bridge_req),
    .cpu_write_i(bridge_write),
    .cpu_addr_i(bridge_addr),
    .cpu_wdata_i(bridge_wdata),
    .cpu_ready_o(bridge_ready),
    .cpu_rdata_o(bridge_rdata),
    .cpu_error_o(bridge_error),
    .dma_req_i(1'b0),
    .dma_write_i(1'b0),
    .dma_addr_i(15'd0),
    .dma_wdata_i(48'd0),
    .dma_ready_o(unused_dma_ready),
    .dma_rdata_o(unused_dma_rdata),
    .dma_error_o(unused_dma_error),
    .cs_n(dram_cs_n),
    .ras_n(dram_ras_n),
    .cas_n(dram_cas_n),
    .we_n(dram_we_n),
    .ba(dram_ba),
    .a(dram_a),
    .dq_o(dram_dq_o),
    .dq_i(dram_dq_i),
    .dqm(dram_dqm),
    .rdy_i(dram_rdy_i),
    .refresh_active_o(dram_refresh_active_o),
    .refresh_pending_o(dram_refresh_pending_o),
    .refresh_row_o(dram_refresh_row_o),
    .refresh_count_o(dram_refresh_count_o),
    .dma_starve_o(dram_dma_starve_o),
    .dma_starved_o(dram_dma_starved_o)
  );

  assign unused_dma_addr = 15'd0;
  assign unused_dma_wdata = 48'd0;

endmodule

`endif  // BESM6_SOC_DRAM_TOP_SV
