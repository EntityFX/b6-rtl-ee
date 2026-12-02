// besm6_soc_top -- first integrated SoC slice.
//
// Step 1 scope:
//   besm6_cpu_top -> besm6_bus -> besm6_mem_controller -> external SRAM.
// Step 2 adds the constant MONSYS bootstrap ROM as a read overlay only.
// Step 3 adds the first interrupt/supervisor/MMU integration slice:
//
//   * besm6_irq_ctrl owns cause latching, masking and vector selection.  The
//     CPU IRQ ports are driven only through this controller; the external
//     source/mask/base ports are the CSR boundary.
//   * besm6_supervisor is instantiated for profile/privilege/fault
//     observability.  Its transfer-decision outputs are exposed but are NOT
//     connected to the CPU/xc service path, so the existing hosted service
//     stand-ins keep working unchanged.  The configured default is hosted.
//   * besm6_mmu runs in identity/bypass mode only.  Its status outputs are
//     exposed for the next step, but the CPU bus address path does not pass
//     through it yet.
//
// The DRAM controller and hosted service tiles remain top-level hooks so they
// can be wired one at a time without perturbing the frozen CPU boundary.
//
// Bus routing:
//   * CPU fetch is a read-only 24-bit bus master; the CPU's 15-bit word address
//     is zero-extended.  `fetch_size`/`fetch_be` are metadata only; the memory
//     controller transfers whole 48-bit words.
//   * CPU operand traffic is the data master.
//   * `service_*` is the future DMA/peripheral master, exposed on this top.
//   * Refresh is exposed as a separate highest-priority bus hook.  For Step 1
//     the testbench holds it low; a DRAM controller will assert it later.
//
// The bus has a single mc_* master port.  mc_src_o selects which memory
// controller port owns the current transaction:
//   0 = refresh -> benign data read of address 0
//   1 = fetch   -> controller fetch port
//   2 = data    -> controller data port
//   3 = service -> controller data port
// Ready/rdata/error are muxed back combinationally from the selected port.
//
// The zero-operand rule remains in the CPU; physical address 0 in SRAM is
// ordinary memory, as required by the reference machine and media/DMA.
`ifndef BESM6_SOC_TOP_SV
`define BESM6_SOC_TOP_SV

module besm6_soc_top (
  input  logic        clk,
  input  logic        rst,

  // Machine/CPU control.
  input  logic        clear_i,
  input  logic        privileged_i,
  input  logic        boot_load_i,
  input  logic [14:0] boot_k_i,
  input  logic        boot_h_i,

  // Bootstrap ROM.  `boot_overlay_en_i` aliases the 21 constant words into the
  // CPU read path without copying them into SRAM.  The copy port is exposed but
  // not driven by Step 2; asserting boot_copy_start_i without a ready source
  // holds the loader busy (documented integration hook).
  input  logic        boot_overlay_en_i,
  input  logic        boot_copy_start_i,
  output logic        boot_copy_busy_o,
  output logic        boot_copy_done_o,
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,
  output logic        boot_ov_hit_o,
  output logic [47:0] boot_ov_rdata_o,

  // Refresh hook (future DRAM controller).
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // Future DMA/peripheral bus master; tie low in the first smoke harness.
  input  logic        service_req_i,
  input  logic        service_write_i,
  input  logic [23:0] service_addr_i,
  input  logic [47:0] service_wdata_i,
  input  logic [5:0]  service_be_i,
  input  logic [1:0]  service_size_i,
  output logic        service_ready_o,
  output logic [47:0] service_rdata_o,
  output logic        service_error_o,

  // Single-port SRAM adapter (or external SRAM pins in a real build).
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [14:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // Memory-controller hook points; both tied low inside Step 1.
  input  logic        dram_refresh_busy_i,
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // Extracode / supervisor boundary, passed through from the CPU.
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

  // IRQ controller CSR boundary.  `irq_src_i` are asynchronous level inputs;
  // the controller synchronizes and edge-latches them.  `irq_ack_o` is the
  // CPU's one-cycle acceptance pulse and is fed back into the controller.
  input  logic [7:0]  irq_src_i = 8'd0,
  input  logic [7:0]  irq_mask_i = 8'd0,
  input  logic [8:0]  irq_vector_base_i = 9'd0,
  output logic        irq_ack_o,
  output logic [7:0]  irq_pending_o,
  output logic [2:0]  irq_index_o,
  output logic        irq_valid_o,
  output logic [8:0]  irq_vector_o,
  // CPU interrupt/supervisor observations through the SoC boundary.
  output logic        irq_supervisor_o,
  output logic [14:0] irq_return_k_o,
  output logic        irq_return_h_o,

  // Supervisor CSR boundary and observability.  `sup_profile_hosted_i` is
  // continuously programmed into the profile register (hosted is the intended
  // default); the service-present bitmap is likewise a live CSR input.  The
  // supervisor transfer decisions are exported for observation only.
  input  logic        sup_profile_hosted_i = 1'b1,
  input  logic [79:0] sup_service_present_i = 80'd0,
  output logic        sup_profile_hosted_o,
  output logic        sup_privileged_o,
  output logic        sup_saved_privileged_o,
  output logic        sup_xc_vector_valid_o,
  output logic [8:0]  sup_xc_vector_o,
  output logic        sup_service_select_o,
  output logic        sup_xc_trap_o,
  output logic [79:0] sup_service_present_o,
  output logic [2:0]  sup_fault_count_o,
  output logic        sup_fault_overflow_o,
  output logic [3:0]  sup_fault_last_code_o,

  // MMU CSR/status boundary.  The MMU is identity/bypass only in this step and
  // its translated address is NOT inserted into the CPU bus path.
  input  logic        mmu_bypass_i = 1'b1,
  input  logic        mmu_csr_we_i = 1'b0,
  input  logic [5:0]  mmu_csr_addr_i = 6'd0,
  input  logic [12:0] mmu_csr_wdata_i = 13'd0,
  input  logic        mmu_rom_en_i = 1'b0,
  input  logic [5:0]  mmu_rom_base_i = 6'd0,
  input  logic [5:0]  mmu_rom_end_i = 6'd0,
  output logic [14:0] mmu_paddr_o,
  output logic [23:0] mmu_sys_addr_o,
  output logic        mmu_fault_o,
  output logic [2:0]  mmu_fault_code_o,
  output logic        mmu_active_o,

  // E67 debug-watch arm/observe pass-through.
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
  output logic [224:0] m_flat_o
);
  localparam logic [1:0] MC_SRC_REFRESH = 2'd0;
  localparam logic [1:0] MC_SRC_FETCH   = 2'd1;

  // CPU fetch/data boundary signals.
  logic [14:0] cpu_fetch_addr;
  logic        cpu_fetch_req;
  logic        cpu_fetch_ready;
  logic [47:0] cpu_fetch_data;
  logic        cpu_fetch_error;

  logic        cpu_mem_req;
  logic        cpu_mem_write;
  logic [14:0] cpu_mem_addr;
  logic [47:0] cpu_mem_wdata;
  logic [5:0]  cpu_mem_be;
  logic [1:0]  cpu_mem_size;
  logic        cpu_mem_ready;
  logic [47:0] cpu_mem_rdata;
  logic        cpu_mem_error;

  // Bus master ports derived from the CPU.
  logic        bus_fetch_req;
  logic        bus_fetch_ready;
  logic [47:0] bus_fetch_rdata;
  logic        bus_fetch_error;
  logic        bus_data_req;
  logic        bus_data_ready;
  logic [47:0] bus_data_rdata;
  logic        bus_data_error;

  // Single bus -> memory-controller port.
  logic        mc_req;
  logic        mc_write;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size;
  logic [1:0]  mc_src;
  logic        mc_ready;
  logic [47:0] mc_rdata;
  logic        mc_error;

  logic        mc_fetch_req;
  logic        mc_fetch_ready;
  logic [47:0] mc_fetch_rdata;
  logic        mc_fetch_error;
  logic        mc_data_req;
  logic        mc_data_ready;
  logic [47:0] mc_data_rdata;
  logic        mc_data_error;

  // Bootstrap ROM overlay signals.  A data request wins the address mux; a
  // fetch uses the fetch address when no operand access is outstanding.
  logic [14:0] boot_ov_addr;
  logic        boot_ov_hit;
  logic [47:0] boot_ov_rdata;

  // Controller -> CPU interrupt boundary.
  logic        cpu_irq;
  logic [8:0]  cpu_irq_vector;
  // Current privilege view used by the observability-only supervisor/MMU.
  logic        current_privileged;

  // ---------------------------------------------------------------------
  // CPU -> bus adaptation.
  // ---------------------------------------------------------------------
  assign bus_fetch_req     = cpu_fetch_req;
  assign cpu_fetch_ready   = bus_fetch_ready;
  assign cpu_fetch_error   = bus_fetch_error;

  assign bus_data_req      = cpu_mem_req;
  assign cpu_mem_ready     = bus_data_ready;
  assign cpu_mem_error     = bus_data_error;

  // A ROM hit overrides the SRAM read data but not the bus handshake.  The bus
  // still performs the physical cycle, so ready/error timing stays unchanged.
  assign boot_ov_addr      = cpu_mem_req ? cpu_mem_addr : cpu_fetch_addr;
  assign cpu_fetch_data    = (boot_overlay_en_i && boot_ov_hit && !cpu_mem_req)
                             ? boot_ov_rdata : bus_fetch_rdata;
  assign cpu_mem_rdata     = (boot_overlay_en_i && boot_ov_hit && cpu_mem_req)
                             ? boot_ov_rdata : bus_data_rdata;
  assign boot_ov_hit_o     = boot_ov_hit;
  assign boot_ov_rdata_o   = boot_ov_rdata;

  besm6_cpu_top u_cpu (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),

    .fetch_addr_o(cpu_fetch_addr),
    .fetch_req_o(cpu_fetch_req),
    .fetch_ready_i(cpu_fetch_ready),
    .fetch_data_i(cpu_fetch_data),
    .fetch_error_i(cpu_fetch_error),

    .mem_req_o(cpu_mem_req),
    .mem_write_o(cpu_mem_write),
    .mem_addr_o(cpu_mem_addr),
    .mem_wdata_o(cpu_mem_wdata),
    .mem_be_o(cpu_mem_be),
    .mem_size_o(cpu_mem_size),
    .mem_ready_i(cpu_mem_ready),
    .mem_rdata_i(cpu_mem_rdata),
    .mem_error_i(cpu_mem_error),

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

    .irq_i(cpu_irq),
    .irq_vector_i(cpu_irq_vector),
    .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),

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

  // ---------------------------------------------------------------------
  // Interrupt controller.  It is the only driver of the CPU IRQ inputs and is
  // acknowledged by the CPU's acceptance pulse.
  // ---------------------------------------------------------------------
  besm6_irq_ctrl u_irq (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .irq_src_i(irq_src_i),
    .irq_mask_i(irq_mask_i),
    .irq_ack_i(irq_ack_o),
    .irq_vector_base_i(irq_vector_base_i),

    .irq_o(cpu_irq),
    .irq_vector_o(cpu_irq_vector),
    .pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o)
  );

  assign irq_vector_o = cpu_irq_vector;

  // ---------------------------------------------------------------------
  // Supervisor policy/status.  Profile and service bitmap are live CSR
  // inputs; the profile write enable is asserted so `sup_profile_hosted_i`
  // is authoritative (its port default is 1 = hosted).  The
  // xc/service decision outputs are exported for observation and deliberately
  // do not drive the CPU or the testbench service path.
  // ---------------------------------------------------------------------
  assign current_privileged = privileged_i || irq_supervisor_o;

  besm6_supervisor u_sup (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .profile_hosted_i(sup_profile_hosted_i),
    .profile_we_i(1'b1),
    .profile_hosted_o(sup_profile_hosted_o),

    .supervisor_ret_i(1'b0),
    .privileged_o(sup_privileged_o),
    .saved_privileged_o(sup_saved_privileged_o),

    .xc_req_i(xc_req_o),
    .xc_opcode_i(xc_opcode_o),
    .xc_supervisor_i(xc_supervisor_o),
    .xc_privileged_i(xc_privileged_o),

    .xc_vector_valid_o(sup_xc_vector_valid_o),
    .xc_vector_o(sup_xc_vector_o),
    .service_select_o(sup_service_select_o),
    .xc_trap_o(sup_xc_trap_o),

    .service_present_i(sup_service_present_i),
    .service_present_we_i(1'b1),
    .service_present_o(sup_service_present_o),

    .fault_we_i(1'b0),
    .fault_code_i(4'd0),
    .fault_opcode_i(7'd0),
    .fault_vector_i(9'd0),
    .fault_addr_i(15'd0),
    .fault_privileged_i(1'b0),
    .fault_index_i(2'd0),
    .fault_log_o(),
    .fault_log_valid_o(),
    .fault_count_o(sup_fault_count_o),
    .fault_overflow_o(sup_fault_overflow_o),
    .fault_last_code_o(sup_fault_last_code_o)
  );

  // ---------------------------------------------------------------------
  // MMU in identity/bypass mode.  The translated address and fault status are
  // exposed for the next integration step, but the CPU/bus/MC path below stays
  // on the untranslated 15-bit address.
  // ---------------------------------------------------------------------
  besm6_mmu u_mmu (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .csr_we_i(mmu_csr_we_i),
    .csr_addr_i(mmu_csr_addr_i),
    .csr_wdata_i(mmu_csr_wdata_i),

    .bypass_i(mmu_bypass_i),

    .vaddr_i(cpu_mem_req ? cpu_mem_addr : cpu_fetch_addr),
    .access_i(cpu_mem_req ? (cpu_mem_write ? 2'd2 : 2'd1) : 2'd0),
    .supervisor_i(current_privileged),

    .rom_en_i(mmu_rom_en_i),
    .rom_base_i(mmu_rom_base_i),
    .rom_end_i(mmu_rom_end_i),

    .paddr_o(mmu_paddr_o),
    .sys_addr_o(mmu_sys_addr_o),
    .fault_o(mmu_fault_o),
    .fault_code_o(mmu_fault_code_o)
  );

  assign mmu_active_o = !mmu_bypass_i;

  // Constant MONSYS bootstrap image.  The synchronous read port and copy
  // stream are not used by Step 2; only the combinational overlay is wired.
  besm6_boot_rom u_boot (
    .clk(clk),
    .rst(rst),
    .rd_req_i(1'b0),
    .rd_addr_i(15'd0),
    .rd_ready_o(),
    .rd_rdata_o(),
    .rd_hit_o(),
    .reset_k_o(boot_reset_k_o),
    .reset_h_o(boot_reset_h_o),
    .ov_addr_i(boot_ov_addr),
    .ov_rdata_o(boot_ov_rdata),
    .ov_hit_o(boot_ov_hit),
    .copy_start_i(boot_copy_start_i),
    .copy_busy_o(boot_copy_busy_o),
    .copy_done_o(boot_copy_done_o),
    .copy_valid_o(),
    .copy_addr_o(),
    .copy_wdata_o(),
    .copy_ready_i(1'b0)
  );

  besm6_bus u_bus (
    .clk(clk),
    .rst(rst),
    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .fetch_req_i(bus_fetch_req),
    .fetch_write_i(1'b0),
    .fetch_addr_i({9'd0, cpu_fetch_addr}),
    .fetch_wdata_i(48'd0),
    .fetch_be_i(6'h3F),
    .fetch_size_i(2'b00),
    .fetch_ready_o(bus_fetch_ready),
    .fetch_rdata_o(bus_fetch_rdata),
    .fetch_error_o(bus_fetch_error),

    .data_req_i(bus_data_req),
    .data_write_i(cpu_mem_write),
    .data_addr_i({9'd0, cpu_mem_addr}),
    .data_wdata_i(cpu_mem_wdata),
    .data_be_i(cpu_mem_be),
    .data_size_i(cpu_mem_size),
    .data_ready_o(bus_data_ready),
    .data_rdata_o(bus_data_rdata),
    .data_error_o(bus_data_error),

    .service_req_i(service_req_i),
    .service_write_i(service_write_i),
    .service_addr_i(service_addr_i),
    .service_wdata_i(service_wdata_i),
    .service_be_i(service_be_i),
    .service_size_i(service_size_i),
    .service_ready_o(service_ready_o),
    .service_rdata_o(service_rdata_o),
    .service_error_o(service_error_o),

    .mc_req_o(mc_req),
    .mc_write_o(mc_write),
    .mc_addr_o(mc_addr),
    .mc_wdata_o(mc_wdata),
    .mc_be_o(mc_be),
    .mc_size_o(mc_size),
    .mc_src_o(mc_src),
    .mc_ready_i(mc_ready),
    .mc_rdata_i(mc_rdata),
    .mc_error_i(mc_error)
  );

  // ---------------------------------------------------------------------
  // Bus mc_src demux onto the controller's two ports.
  // ---------------------------------------------------------------------
  assign mc_fetch_req  = mc_req && (mc_src == MC_SRC_FETCH);
  assign mc_data_req   = mc_req && (mc_src != MC_SRC_FETCH);

  assign mc_ready      = (mc_src == MC_SRC_FETCH) ? mc_fetch_ready : mc_data_ready;
  assign mc_rdata      = (mc_src == MC_SRC_FETCH) ? mc_fetch_rdata : mc_data_rdata;
  assign mc_error      = (mc_src == MC_SRC_FETCH) ? mc_fetch_error : mc_data_error;

  besm6_mem_controller u_mc (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .data_req_i(mc_data_req),
    .data_write_i(mc_write),
    .data_addr_i(mc_addr),
    .data_wdata_i(mc_wdata),
    .data_be_i(mc_be),
    .data_size_i(mc_size),
    .data_ready_o(mc_data_ready),
    .data_rdata_o(mc_data_rdata),
    .data_error_o(mc_data_error),

    .fetch_req_i(mc_fetch_req),
    .fetch_addr_i(mc_addr),
    .fetch_ready_o(mc_fetch_ready),
    .fetch_rdata_o(mc_fetch_rdata),
    .fetch_error_o(mc_fetch_error),

    .mem_req_o(sram_req_o),
    .mem_write_o(sram_write_o),
    .mem_addr_o(sram_addr_o),
    .mem_wdata_o(sram_wdata_o),
    .mem_be_o(sram_be_o),
    .mem_ready_i(sram_ready_i),
    .mem_rdata_i(sram_rdata_i),
    .mem_error_i(sram_error_i),

    .page_write_protect_i(1'b0),
    .refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o)
  );

endmodule

`endif  // BESM6_SOC_TOP_SV
