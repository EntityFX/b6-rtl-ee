  // ---------------------------------------------------------------------
  // Boot ROM: one instance supplies reset vector, overlay and copy stream.
  // ---------------------------------------------------------------------
  assign boot_ov_addr = cpu_mem_req ? cpu_mem_addr : cpu_fetch_addr;

  besm6_boot_rom u_boot (
    .clk(clk),
    .rst(rst_boot),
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
    .copy_start_i(boot_copy_start),
    .copy_busy_o(rom_copy_busy),
    .copy_done_o(rom_copy_done),
    .copy_valid_o(rom_copy_valid),
    .copy_addr_o(rom_copy_addr),
    .copy_wdata_o(rom_copy_wdata),
    .copy_ready_i(boot_copy_ready)
  );

  // Separate combinational fetch view prevents the data-address selector from
  // feeding the instruction decoder back through the shared ROM overlay. The
  // CPU issues fetch and operand requests in mutually exclusive phases; the
  // existing u_boot view remains the data/diagnostic port and copy owner.
  besm6_boot_rom u_boot_fetch_view (
    .clk(clk), .rst(rst_boot),
    .rd_req_i(1'b0), .rd_addr_i(15'd0), .rd_ready_o(), .rd_rdata_o(), .rd_hit_o(),
    .reset_k_o(), .reset_h_o(),
    .ov_addr_i(cpu_fetch_addr), .ov_rdata_o(boot_fetch_ov_rdata),
    .ov_hit_o(boot_fetch_ov_hit),
    .copy_start_i(1'b0), .copy_busy_o(), .copy_done_o(), .copy_valid_o(),
    .copy_addr_o(), .copy_wdata_o(), .copy_ready_i(1'b0)
  );

  assign boot_ov_hit_o   = boot_ov_hit;
  assign boot_ov_rdata_o = boot_ov_rdata;

  // ---------------------------------------------------------------------
  // Boot sequencer.  In internal-boot mode the CPU is held until the copy and
  // the posted SRAM write drain complete; the PULSE cycle loads K/H and the
  // overlay is released at the same time.  In direct-entry mode the sequencer
  // stays idle and the external boot ports drive the CPU.
  // ---------------------------------------------------------------------
  assign boot_active        = boot_enable_i && !boot_done_q;
  assign service_boot_mode_o = boot_active;
  assign boot_overlay_en_o  = boot_enable_i ? ~boot_done_q : 1'b0;
  assign boot_done_o        = boot_enable_i ? boot_done_q : 1'b1;
  assign boot_error_o       = boot_enable_i &&
                              (boot_copy_error || (state_q == ST_ERROR));
  assign boot_copy_busy_o   = boot_busy;
  assign boot_copy_done_o   = boot_copy_terminal_done;

  assign cpu_boot_load = boot_enable_i ? ~boot_done_q : boot_load_i;
  assign cpu_boot_k    = boot_enable_i
                         ? ((state_q == ST_PULSE) ? boot_reset_k_o : 15'd0)
                         : boot_k_i;
  assign cpu_boot_h    = boot_enable_i
                         ? ((state_q == ST_PULSE) ? boot_reset_h_o : 1'b0)
                         : boot_h_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q     <= ST_IDLE;
      boot_done_q <= 1'b0;
      drain_q     <= 2'd0;
    end else if (!boot_enable_i) begin
      // Direct-entry strap: no ROM copy ownership.
      state_q     <= ST_IDLE;
      boot_done_q <= 1'b0;
      drain_q     <= 2'd0;
    end else begin
      case (state_q)
        ST_IDLE: state_q <= ST_START;

        ST_START: state_q <= ST_WAIT;  // one-cycle copy start pulse

        ST_WAIT: begin
          if (boot_copy_error)
            state_q <= ST_ERROR;
          else if (boot_copy_terminal_done) begin
            drain_q <= 2'd0;
            state_q <= ST_DRAIN;
          end
        end

        ST_DRAIN: begin
          // Posted stores can leave at most one idle SRAM cycle between
          // writes; four consecutive idle cycles mean the queue has drained.
          // The CPU is still held, so no fetch can compete here.
          if (sram_req_o)
            drain_q <= 2'd0;
          else if (drain_q == 2'd3)
            state_q <= ST_PULSE;
          else
            drain_q <= drain_q + 2'd1;
        end

        ST_PULSE: begin
          boot_done_q <= 1'b1;
          state_q     <= ST_RUN;
        end

        ST_RUN: begin
          boot_done_q <= 1'b1;
          state_q     <= ST_RUN;
        end

        ST_ERROR: state_q <= ST_ERROR;

        default: state_q <= ST_IDLE;
      endcase
    end
  end

  // ---------------------------------------------------------------------
  // Boot copy master and the service-bus ownership mux.
  // ---------------------------------------------------------------------
  besm6_boot_copy u_copy (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(1'b0),
    .start_i(copy_start),
    .busy_o(boot_busy),
    .done_o(boot_copy_terminal_done),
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
    .service_rdata_i(service_rdata),
    .service_error_i(copy_service_error)
  );

  assign copy_start = boot_enable_i && (state_q == ST_START);

  // ---------------------------------------------------------------------
  // Service-bus ownership.  The arbiter replaces the old two-way mux; the
  // pre-arbiter fallback wiring (documented for comparison) was:
  //   service_req   = boot_active ? copy_service_req   : xc_mem_req;
  //   service_write = boot_active ? copy_service_write : xc_mem_write;
  //   service_addr  = boot_active ? copy_service_addr  : {9'd0, xc_mem_addr};
  //   service_wdata = boot_active ? copy_service_wdata : xc_mem_wdata;
  //   service_be    = boot_active ? copy_service_be    : 6'h3F;
  //   service_size  = boot_active ? copy_service_size  : 2'b00;
  // The copy engine is selected only while boot_active_i is high; the wrapper
  // wins post-boot and external DMA is the starvation-protected third master.
  // ---------------------------------------------------------------------
  assign copy_service_ready = svc_boot_ready;
  assign copy_service_error = svc_boot_error;
  assign xc_mem_ready       = svc_wrap_ready;
  assign xc_mem_rdata       = svc_wrap_rdata;

  besm6_service_arbiter u_service_arb (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),
    .boot_active_i(boot_active),

    .m_boot_req_i(copy_service_req),
    .m_boot_write_i(copy_service_write),
    .m_boot_addr_i(copy_service_addr),
    .m_boot_wdata_i(copy_service_wdata),
    .m_boot_be_i(copy_service_be),
    .m_boot_size_i(copy_service_size),
    .m_boot_ready_o(svc_boot_ready),
    .m_boot_rdata_o(svc_boot_rdata),
    .m_boot_error_o(svc_boot_error),

    .m_wrap_req_i(xc_mem_req),
    .m_wrap_write_i(xc_mem_write),
    .m_wrap_addr_i({9'd0, xc_mem_addr}),
    .m_wrap_wdata_i(xc_mem_wdata),
    .m_wrap_be_i(6'h3F),
    .m_wrap_size_i(2'b00),
    .m_wrap_ready_o(svc_wrap_ready),
    .m_wrap_rdata_o(svc_wrap_rdata),
    .m_wrap_error_o(svc_wrap_error),

    .m_ext_req_i(ext_service_req),
    .m_ext_write_i(ext_service_write),
    .m_ext_addr_i(ext_service_addr),
    .m_ext_wdata_i(ext_service_wdata),
    .m_ext_be_i(ext_service_be),
    .m_ext_size_i(ext_service_size),
    .m_ext_ready_o(svc_ext_ready),
    .m_ext_rdata_o(svc_ext_rdata),
    .m_ext_error_o(svc_ext_error),

    .s_req_o(service_req),
    .s_write_o(service_write),
    .s_addr_o(service_addr),
    .s_wdata_o(service_wdata),
    .s_be_o(service_be),
    .s_size_o(service_size),
    .s_ready_i(service_ready),
    .s_rdata_i(service_rdata),
    .s_error_i(service_error),

    .owner_o(svc_owner),
    .grant_o(svc_grant),
    .busy_o(svc_busy),
    .complete_o(svc_complete),
    .blocked_o(svc_blocked)
  );

  assign ext_service_ready_o  = svc_ext_ready;
  assign ext_service_rdata_o  = svc_ext_rdata;
  assign ext_service_error_o  = svc_ext_error;
  assign ext_service_owner_o  = svc_owner;
  assign ext_service_busy_o   = svc_busy;
  assign ext_service_grant_o  = svc_grant[2];

  // ---------------------------------------------------------------------
  // CPU.  xc boundary -> hosted wrapper; IRQ boundary -> controller.
  // ---------------------------------------------------------------------
  `include "soc/besm6_soc_cpu.svh"

  // Derived CPU memory handshake with the registered fault response and the
  // boot overlay mux on the read-data path.
  assign cpu_fetch_ready = fetch_fault_seen_q | bus_fetch_ready;
  assign cpu_fetch_error = fetch_fault_seen_q | bus_fetch_error;
  assign cpu_fetch_data  = fetch_fault_seen_q ? 48'd0 :
                            (boot_overlay_en_o && boot_fetch_ov_hit)
                            ? boot_fetch_ov_rdata : bus_fetch_rdata;

  assign cpu_mem_ready   = data_fault_seen_q | bus_data_ready;
  assign cpu_mem_error   = data_fault_seen_q | bus_data_error;
  assign cpu_mem_rdata   = data_fault_seen_q ? 48'd0 :
                           (boot_overlay_en_o && boot_ov_hit && cpu_mem_req)
                           ? boot_ov_rdata : bus_data_rdata;

