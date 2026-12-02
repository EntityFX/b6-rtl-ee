// besm6_soc_boot_top -- first real cold-start path around besm6_soc_top.
//
// Scope and proof boundary
// ------------------------
// This top proves the ROM -> RAM bootstrap plumbing and the reset vector:
//
//   1. after reset it runs exactly one besm6_boot_copy walk of the 21 constant
//      MONSYS bootstrap words into SRAM through the SoC service bus;
//   2. it holds the CPU in the bootstrap load state while the copy and the
//      posted write-queue drain complete;
//   3. it pulses the CPU boot_load port with the boot ROM's reset vector
//      (K = 1032 / 0o2010, H = 0);
//   4. it disables the boot-ROM overlay before releasing the CPU, so the first
//      instruction fetch reads the copied words out of SRAM.
//
// It does NOT boot MONSYS.  The copied loader is the 21-word bootstrap image
// only; the CPU is released at its first instruction and no host/OS loader,
// devices, MMU map or service stack is run here.  A separate test stops after
// the first post-boot fetch instead of executing the loader.
//
// Why a local besm6_boot_rom instance
// -----------------------------------
// besm6_soc_top owns the constant overlay and reset-vector outputs, but it does
// not export the ROM copy stream (copy_valid/copy_addr/copy_wdata/copy_ready).
// Its internal copy port is intentionally an unused integration hook.  This
// wrapper therefore instantiates a second besm6_boot_rom for the copy stream
// and still consumes the SoC top's own overlay/reset-vector outputs.  Both
// instances decode the same constant image, so this is a wiring limitation,
// not a second image.
//
// Service-master mux
// ------------------
// The SoC has one service/DMA master port.  Before boot_done the wrapper
// selects the besm6_boot_copy master; after boot_done it selects the external
// service port.  The external port is idle unless its request input is
// asserted, so the released SoC presents an idle service master.
`ifndef BESM6_SOC_BOOT_TOP_SV
`define BESM6_SOC_BOOT_TOP_SV

module besm6_soc_boot_top (
  input  logic        clk,
  input  logic        rst,

  // Machine/CPU control.  clear_i is a CPU clear only; the boot sequencer is
  // reset by rst.
  input  logic        clear_i,
  input  logic        privileged_i,

  // Boot lifecycle and observability.
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,
  output logic        boot_load_o,
  output logic        boot_overlay_en_o,
  output logic        boot_done_o,
  output logic        copy_busy_o,
  output logic        copy_done_o,
  output logic        error_o,

  // SoC top boot-ROM overlay view (address taken from the CPU fetch/data
  // address).  The overlay is enabled only until boot_done.
  output logic        boot_ov_hit_o,
  output logic [47:0] boot_ov_rdata_o,

  // Refresh hook.
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // External service/DMA master, selected after boot_done.
  input  logic        ext_service_req_i = 1'b0,
  input  logic        ext_service_write_i = 1'b0,
  input  logic [23:0] ext_service_addr_i = 24'd0,
  input  logic [47:0] ext_service_wdata_i = 48'd0,
  input  logic [5:0]  ext_service_be_i = 6'd0,
  input  logic [1:0]  ext_service_size_i = 2'd0,
  output logic        ext_service_ready_o,
  output logic [47:0] ext_service_rdata_o,
  output logic        ext_service_error_o,

  // Selected service master driven into besm6_soc_top, plus the selected
  // master's response.  During boot this is the besm6_boot_copy master; after
  // boot_done it is the external master.
  output logic        service_copy_mode_o,
  output logic        service_req_o,
  output logic        service_write_o,
  output logic [23:0] service_addr_o,
  output logic [47:0] service_wdata_o,
  output logic [5:0]  service_be_o,
  output logic [1:0]  service_size_o,
  output logic        service_ready_o,
  output logic [47:0] service_rdata_o,
  output logic        service_error_o,

  // Single-port SRAM adapter (the SoC's CPU/bus/memory-controller port).
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [14:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // Memory-controller status hooks.
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // Extracode / supervisor boundary, passed through to the CPU.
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
  input  logic        xc_done_i = 1'b0,
  input  logic [47:0] xc_a_i = 48'd0,
  input  logic        xc_a_we_i = 1'b0,
  input  logic [5:0]  xc_r_i = 6'd0,
  input  logic        xc_r_we_i = 1'b0,
  input  logic        xc_halt_i = 1'b0,
  input  logic        xc_trap_i = 1'b0,
  input  logic        xc_unsupported_i = 1'b0,
  input  logic        xc_vector_i = 1'b0,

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
  localparam logic [2:0] ST_IDLE  = 3'd0;
  localparam logic [2:0] ST_START = 3'd1;
  localparam logic [2:0] ST_WAIT  = 3'd2;
  localparam logic [2:0] ST_DRAIN = 3'd3;
  localparam logic [2:0] ST_PULSE = 3'd4;
  localparam logic [2:0] ST_RUN   = 3'd5;
  localparam logic [2:0] ST_ERROR = 3'd6;

  // Boot sequencer state.
  logic [2:0] state_q;
  logic       boot_done_q;
  logic [1:0] drain_q;

  // CPU bootstrap load mux.
  logic [14:0] boot_k_sel;
  logic        boot_h_sel;

  // Copy ROM stream and boot_copy master state.
  logic        copy_start;
  logic        rom_copy_busy;
  logic        rom_copy_done;
  logic        rom_copy_valid;
  logic [14:0] rom_copy_addr;
  logic [47:0] rom_copy_wdata;

  logic        boot_busy;
  logic        boot_copy_done;
  logic        boot_copy_error;
  logic        boot_copy_start;
  logic        boot_copy_ready;

  logic        copy_service_req;
  logic        copy_service_write;
  logic [23:0] copy_service_addr;
  logic [47:0] copy_service_wdata;
  logic [5:0]  copy_service_be;
  logic [1:0]  copy_service_size;
  logic        copy_service_ready;
  logic        copy_service_error;

  // ---------------------------------------------------------------------
  // Boot sequencer.  boot_load and the overlay stay asserted until the copy
  // has completed and the posted SRAM write queue is quiet.  The single PULSE
  // cycle then loads K/H from the SoC top's boot ROM reset vector.
  // ---------------------------------------------------------------------
  assign boot_load_o        = ~boot_done_q;
  assign boot_overlay_en_o  = ~boot_done_q;
  assign boot_done_o        = boot_done_q;

  assign boot_k_sel = (state_q == ST_PULSE) ? boot_reset_k_o : 15'd0;
  assign boot_h_sel = (state_q == ST_PULSE) ? boot_reset_h_o : 1'b0;

  assign copy_start = (state_q == ST_START);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q     <= ST_IDLE;
      boot_done_q <= 1'b0;
      drain_q     <= 2'd0;
    end else begin
      case (state_q)
        ST_IDLE: begin
          state_q <= ST_START;
        end

        ST_START: begin
          // One-cycle start pulse into besm6_boot_copy.
          state_q <= ST_WAIT;
        end

        ST_WAIT: begin
          if (boot_copy_error) begin
            state_q <= ST_ERROR;
          end else if (boot_copy_done) begin
            drain_q <= 2'd0;
            state_q <= ST_DRAIN;
          end
        end

        ST_DRAIN: begin
          // Store completion is posted by the memory controller.  There is at
          // most one idle SRAM cycle between queued writes, so four
          // consecutive idle cycles mean the queue has drained.  No CPU fetch
          // is possible while boot_load is held.
          if (sram_req_o) begin
            drain_q <= 2'd0;
          end else if (drain_q == 2'd3) begin
            state_q <= ST_PULSE;
          end else begin
            drain_q <= drain_q + 2'd1;
          end
        end

        ST_PULSE: begin
          boot_done_q <= 1'b1;
          state_q     <= ST_RUN;
        end

        ST_RUN: begin
          boot_done_q <= 1'b1;
          state_q     <= ST_RUN;
        end

        ST_ERROR: begin
          state_q <= ST_ERROR;
        end

        default: begin
          state_q <= ST_IDLE;
        end
      endcase
    end
  end

  assign copy_busy_o = boot_busy;
  assign copy_done_o = boot_copy_done;
  assign error_o     = boot_copy_error || (state_q == ST_ERROR);

  // ---------------------------------------------------------------------
  // Service master mux.  The external master is selected only after the
  // boot sequence has released the CPU; with its request tied low it is an
  // idle service master.
  // ---------------------------------------------------------------------
  assign service_copy_mode_o = ~boot_done_q;

  assign service_req_o   = service_copy_mode_o ? copy_service_req
                                               : ext_service_req_i;
  assign service_write_o = service_copy_mode_o ? copy_service_write
                                               : ext_service_write_i;
  assign service_addr_o  = service_copy_mode_o ? copy_service_addr
                                               : ext_service_addr_i;
  assign service_wdata_o = service_copy_mode_o ? copy_service_wdata
                                               : ext_service_wdata_i;
  assign service_be_o    = service_copy_mode_o ? copy_service_be
                                               : ext_service_be_i;
  assign service_size_o  = service_copy_mode_o ? copy_service_size
                                               : ext_service_size_i;

  assign copy_service_ready = service_copy_mode_o ? service_ready_o : 1'b0;

  assign ext_service_ready_o = service_copy_mode_o ? 1'b0 : service_ready_o;
  assign ext_service_rdata_o = service_copy_mode_o ? 48'd0 : service_rdata_o;
  assign ext_service_error_o = service_copy_mode_o ? 1'b0 : service_error_o;

  // ---------------------------------------------------------------------
  // Copy-stream ROM.  This instance only supplies copy_valid/addr/wdata; the
  // SoC top's own ROM supplies the overlay view and reset vector below.
  // ---------------------------------------------------------------------
  besm6_boot_rom u_copy_rom (
    .clk(clk),
    .rst(rst),

    .rd_req_i(1'b0),
    .rd_addr_i(15'd0),
    .rd_ready_o(),
    .rd_rdata_o(),
    .rd_hit_o(),

    .reset_k_o(),
    .reset_h_o(),

    .ov_addr_i(15'd0),
    .ov_rdata_o(),
    .ov_hit_o(),

    .copy_start_i(boot_copy_start),
    .copy_busy_o(rom_copy_busy),
    .copy_done_o(rom_copy_done),
    .copy_valid_o(rom_copy_valid),
    .copy_addr_o(rom_copy_addr),
    .copy_wdata_o(rom_copy_wdata),
    .copy_ready_i(boot_copy_ready)
  );

  besm6_boot_copy u_copy (
    .clk(clk),
    .rst(rst),
    .clear_i(1'b0),

    .start_i(copy_start),
    .busy_o(boot_busy),
    .done_o(boot_copy_done),
    .error_o(boot_copy_error),

    .copy_start_o(boot_copy_start),
    .copy_busy_i(rom_copy_busy),
    .copy_done_i(rom_copy_done),
    .copy_valid_i(rom_copy_valid),
    .copy_addr_i(rom_copy_addr),
    .copy_wdata_i(rom_copy_wdata),
    .copy_ready_o(boot_copy_ready),

    .service_req_o(copy_service_req),
    .service_write_o(copy_service_write),
    .service_addr_o(copy_service_addr),
    .service_wdata_o(copy_service_wdata),
    .service_be_o(copy_service_be),
    .service_size_o(copy_service_size),
    .service_ready_i(copy_service_ready),
    .service_rdata_i(service_rdata_o),
    .service_error_i(copy_service_error)
  );

  // ---------------------------------------------------------------------
  // SoC slice.  The boot copy hooks of its internal ROM are left idle; this
  // wrapper supplies the copy stream from u_copy_rom and the reset vector /
  // overlay from the SoC top's own u_boot instance.
  // ---------------------------------------------------------------------
  assign copy_service_error = service_error_o;

  besm6_soc_top u_soc (
    .clk(clk),
    .rst(rst),

    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_o),
    .boot_k_i(boot_k_sel),
    .boot_h_i(boot_h_sel),

    .boot_overlay_en_i(boot_overlay_en_o),
    .boot_copy_start_i(1'b0),
    .boot_copy_busy_o(),
    .boot_copy_done_o(),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .service_req_i(service_req_o),
    .service_write_i(service_write_o),
    .service_addr_i(service_addr_o),
    .service_wdata_i(service_wdata_o),
    .service_be_i(service_be_o),
    .service_size_i(service_size_o),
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

    .dram_refresh_busy_i(1'b0),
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

    // IRQ/supervisor/MMU observability is not part of the cold-start proof;
    // the CPU runs with the quiet defaults of this slice.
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

    .dbg_arm_valid_i(1'b0),
    .dbg_arm_xfer_i(15'd0),
    .dbg_arm_mode_i(2'd0),
    .dbg_arm_watch_i(15'd0),
    .dbg_arm_cont_i(15'd0),
    .dbg_prev_abort_o(),
    .dbg_fetch_armed_o(),
    .dbg_mem_armed_o(),
    .dbg_mode_o(),
    .dbg_watch_addr_o(),
    .dbg_hit_o(),
    .dbg_hit_cont_o(),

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

`endif  // BESM6_SOC_BOOT_TOP_SV
