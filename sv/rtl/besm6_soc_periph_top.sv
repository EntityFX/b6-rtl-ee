// besm6_soc_periph_top -- SoC slice with UART, timer and the MMIO bridge.
//
// This is a new integration top; it does not replace besm6_soc_top.  It wraps:
//
//   besm6_soc_top          CPU + bus + memory controller + IRQ/sup/MMU
//   besm6_periph_bridge    one system-bus slave, CSR windows and IRQ aggregate
//   besm6_uart             real 8N1 console UART (serial pins exposed)
//   besm6_timer            real free-running counter with compare/sticky IRQ
//
// ---------------------------------------------------------------------------
// System-bus master port (CSR/MMIO access)
// ---------------------------------------------------------------------------
// `sys_*` is the external system-bus master port.  It is wired directly to the
// bridge's single-outstanding slave:
//
//   sys_req_i   -> bridge.req_i
//   sys_write_i -> bridge.write_i
//   sys_addr_i  -> bridge.addr_i   (24-bit word address)
//   sys_wdata_i -> bridge.wdata_i
//   sys_be_i    -> bridge.be_i
//   sys_size_i  -> bridge.size_i
//   bridge.ready_o/rdata_o/error_o -> sys_ready_o/rdata_o/error_o
//
// IMPORTANT ABI LIMIT: this master port is currently driven by an external
// CSR agent (the testbench), not by the BESM-6 CPU.  The CPU only has 15-bit
// operand/fetch addresses.  Guest MMIO must travel through the extracode /
// service dispatch path, which owns a 24-bit address and presents it on this
// same system bus.  That CPU service/extracode -> system-bus master wiring is
// future work.  The `xc_*` boundary is left exposed for that next step, and
// besm6_soc_top's own service/DMA port is tied idle here.
//
// ---------------------------------------------------------------------------
// Bridge CSR map (24-bit word addresses, reachable on sys_*)
// ---------------------------------------------------------------------------
//   0xFF0000 supervisor  0x00 ctrl, 0x01/0x02 service bitmap, 0x03..0x05 fault
//   0xFF0100 IRQ         0x00 mask, 0x01 pending (W1C), 0x02 vector base,
//                        0x03 ack (W1P), 0x04 status
//   0xFF0200 MMU         0x00 index, 0x01 entry, 0x02 ctrl, 0x03/0x04 ROM
//   0xFF0300 timer CSR   0x00 count, 0x01 compare, 0x02 control, 0x03 status
//                        (the bridge's own register model, not the real timer)
//   0xFF0400 UART CSR    0x00 baud, 0x01 TX, 0x02 RX, 0x03 status, 0x04 ctrl
//                        (the bridge's own register model, not the real UART)
//   0xFF0500 debug       0x00 ID, 0x01 ctrl, 0x02 status, 0x03/0x04 last access
//   0xFF0800/0900/0A00   math/print/media request windows (NOT attached here)
//   0xFF0B00             real UART request window (adapter map below)
//   0xFF0C00             real timer request window (adapter map below)
//
// Any other address is an explicit bridge error.  The math/print/media
// windows are intentionally left unconnected; a guest access there would hold
// the bridge request, so they are reserved for a later integration step.
//
// ---------------------------------------------------------------------------
// Real UART request window 0xFF0Bxx (low 8 address bits)
// ---------------------------------------------------------------------------
//   0x00  baud divider [15:0]  RW
//   0x04  TX data [7:0]        RW  (staging register)
//   0x08  TX start             W1P (bit 0 starts a frame with the staging byte)
//   0x0C  status               RO  {frame_error, rx_busy, rx_valid,
//                                   tx_busy, tx_ready}
//   0x10  RX data [7:0]        RO  (reading clears rx_valid)
//   0x14  control              WO  bit 0 soft-clears the real UART datapaths
//
// ---------------------------------------------------------------------------
// Real timer request window 0xFF0Cxx (low 8 address bits)
// ---------------------------------------------------------------------------
//   0x00  count [47:0]         RO
//   0x08  compare [47:0]       RW
//   0x10  control              WO  {ack (bit2), clear (bit1), enable (bit0)};
//                                    ack/clear are write-one pulses
//   0x18  status               RO  {irq (bit2), match (bit1), enable (bit0)}
//
// ---------------------------------------------------------------------------
// Interrupt wiring
// ---------------------------------------------------------------------------
//   timer.irq_o                 -> bridge.irq_src_i[0]
//   bridge.irq_o                -> soc_top.irq_src_i[0]
//   bridge.irq_vector_o         -> soc_top.irq_vector_base_i
//   irq_mask_i                  -> soc_top.irq_mask_i
//
// The bridge owns the per-source mask/vector/pending CSRs; the SoC controller
// owns the CPU-facing synchronizer, priority and acknowledge.  With only
// bridge source 0 wired, the selected CPU vector is bridge.irq_vector_o and
// the SoC index is 0.  A CPU `irq_ack_o` clears the SoC pending bit; the
// bridge pending bit is cleared through its IRQ_PENDING/IRQ_ACK CSR (or by the
// source dropping), exactly as a guest handler would.
//
// `irq_supervisor_o`, `irq_return_k_o`/`irq_return_h_o` and `cpu_k_o`/`cpu_h_o`
// expose the CPU handler-entry/return boundary.  `periph_irq_o` and
// `periph_irq_vector_o` expose the bridge aggregate before the SoC controller.
//
// This module is synthesizable RTL: no host call, no foreign-language hook,
// no file I/O and no simulation system task is used.
`ifndef BESM6_SOC_PERIPH_TOP_SV
`define BESM6_SOC_PERIPH_TOP_SV

module besm6_soc_periph_top (
  input  logic        clk,
  input  logic        rst,

  // CPU control / bootstrap.
  input  logic        clear_i,
  input  logic        privileged_i,
  input  logic        boot_load_i,
  input  logic [14:0] boot_k_i,
  input  logic        boot_h_i,
  input  logic        boot_overlay_en_i,
  input  logic        boot_copy_start_i,
  output logic        boot_copy_busy_o,
  output logic        boot_copy_done_o,
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,

  // Memory refresh hook.
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // Single-port SRAM adapter.
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [14:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // DRAM-controller hook points.
  input  logic        dram_refresh_busy_i,
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // System-bus master port (connected to the bridge slave).  This is the
  // current CSR/MMIO access port; see the ABI note above.
  input  logic        sys_req_i,
  input  logic        sys_write_i,
  input  logic [23:0] sys_addr_i,
  input  logic [47:0] sys_wdata_i,
  input  logic [5:0]  sys_be_i,
  input  logic [1:0]  sys_size_i,
  output logic        sys_ready_o,
  output logic [47:0] sys_rdata_o,
  output logic        sys_error_o,

  // Real UART pins.
  output logic        uart_tx_o,
  input  logic        uart_rx_i,

  // CPU-facing IRQ boundary (mask in, ack/pending/vector out).
  input  logic [7:0]  irq_mask_i,
  output logic        irq_ack_o,
  output logic [7:0]  irq_pending_o,
  output logic [2:0]  irq_index_o,
  output logic        irq_valid_o,
  output logic [8:0]  irq_vector_o,
  output logic        irq_supervisor_o,
  output logic [14:0] irq_return_k_o,
  output logic        irq_return_h_o,

  // Bridge aggregate and decode observation before the SoC controller.
  output logic        periph_irq_o,
  output logic [8:0]  periph_irq_vector_o,
  output logic [3:0]  periph_sel_o,
  output logic        periph_busy_o,

  // CPU handler/status visibility.
  output logic        cpu_commit_o,
  output logic        cpu_halt_o,
  output logic        cpu_trap_o,
  output logic        cpu_unsupported_o,
  output logic [14:0] cpu_k_o,
  output logic        cpu_h_o,

  // Extracode/service boundary, reserved for the future guest MMIO path.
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
  input  logic        xc_vector_i
);

  // ---------------------------------------------------------------------
  // Bridge <-> system-bus master and aggregate IRQ.
  // ---------------------------------------------------------------------
  logic        bridge_irq;
  logic [8:0]  bridge_irq_vector;

  // Real UART receive-side outputs used by the bridge CSR model; declared here
  // because the bridge instance connects them before the UART section below.
  logic [7:0]  uart_rx_data;
  logic        uart_rx_valid;

  // Real timer sticky IRQ feeds bridge source 0.
  logic        timer_irq;

  // Bridge peripheral request ports (real UART/timer are attached).
  logic        uart_req;
  logic        uart_wr;
  logic [7:0]  uart_addr;
  logic [47:0] uart_wdata;
  logic        uart_done;
  logic [47:0] uart_rdata;

  logic        timer_req;
  logic        timer_wr;
  logic [7:0]  timer_addr;
  logic [47:0] timer_wdata;
  logic        timer_done;
  logic [47:0] timer_rdata;

  besm6_periph_bridge u_bridge (
    .clk(clk),
    .rst(rst),

    .req_i(sys_req_i),
    .write_i(sys_write_i),
    .addr_i(sys_addr_i),
    .wdata_i(sys_wdata_i),
    .be_i(sys_be_i),
    .size_i(sys_size_i),
    .ready_o(sys_ready_o),
    .rdata_o(sys_rdata_o),
    .error_o(sys_error_o),

    .irq_src_i({7'd0, timer_irq}),
    .irq_o(bridge_irq),
    .irq_vector_o(bridge_irq_vector),

    .uart_rx_valid_i(uart_rx_valid),
    .uart_rx_data_i(uart_rx_data),

    // Math/print/media service ports are not attached in this slice.
    .math_req_o(),
    .math_write_o(),
    .math_addr_o(),
    .math_wdata_o(),
    .math_done_i(1'b0),
    .math_rdata_i(48'd0),

    .print_req_o(),
    .print_write_o(),
    .print_addr_o(),
    .print_wdata_o(),
    .print_done_i(1'b0),
    .print_rdata_i(48'd0),

    .media_req_o(),
    .media_write_o(),
    .media_addr_o(),
    .media_wdata_o(),
    .media_done_i(1'b0),
    .media_rdata_i(48'd0),

    .uart_req_o(uart_req),
    .uart_write_o(uart_wr),
    .uart_addr_o(uart_addr),
    .uart_wdata_o(uart_wdata),
    .uart_done_i(uart_done),
    .uart_rdata_i(uart_rdata),

    .timer_req_o(timer_req),
    .timer_write_o(timer_wr),
    .timer_addr_o(timer_addr),
    .timer_wdata_o(timer_wdata),
    .timer_done_i(timer_done),
    .timer_rdata_i(timer_rdata),

    .periph_sel_o(periph_sel_o),
    .periph_busy_o(periph_busy_o)
  );

  assign periph_irq_o        = bridge_irq;
  assign periph_irq_vector_o = bridge_irq_vector;

  // ---------------------------------------------------------------------
  // Real UART instance and its request-window adapter.
  // ---------------------------------------------------------------------
  logic [15:0] uart_baud_q;
  logic [7:0]  uart_tx_data_q;
  logic [7:0]  uart_rx_data_q;
  logic        uart_rx_valid_q;

  logic        uart_tx;
  logic        uart_tx_ready;
  logic        uart_tx_busy;
  logic        uart_rx_busy;
  logic        uart_frame_error;
  logic [4:0]  uart_status;

  logic        uart_tx_start;
  logic        uart_clear;

  logic        uart_req_d;
  logic        uart_pulse;
  logic        uart_wr_pulse;
  logic        uart_rd_pulse;

  // Effective status: the module rx_valid is a one-cycle pulse, so substitute
  // the adapter's buffered flag for the CSR view.
  logic [4:0]  uart_status_csr;
  assign uart_status_csr = {uart_frame_error, uart_rx_busy, uart_rx_valid_q,
                            uart_tx_busy, uart_tx_ready};

  assign uart_pulse    = uart_req && !uart_req_d;
  assign uart_wr_pulse = uart_pulse && uart_wr;
  assign uart_rd_pulse = uart_pulse && !uart_wr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      uart_req_d <= 1'b0;
    else
      uart_req_d <= uart_req;
  end

  besm6_uart u_uart (
    .clk(clk),
    .rst(rst),
    .clear_i(uart_clear),
    .baud_div_i(uart_baud_q),
    .tx_start_i(uart_tx_start),
    .tx_data_i(uart_tx_data_q),
    .tx_o(uart_tx),
    .tx_ready_o(uart_tx_ready),
    .tx_busy_o(uart_tx_busy),
    .rx_i(uart_rx_i),
    .rx_data_o(uart_rx_data),
    .rx_valid_o(uart_rx_valid),
    .rx_busy_o(uart_rx_busy),
    .rx_frame_error_o(uart_frame_error),
    .status_o(uart_status)
  );

  assign uart_tx_o = uart_tx;

  // ---------------------------------------------------------------------
  // Real timer instance and its request-window adapter.
  // ---------------------------------------------------------------------
  logic [47:0] timer_count;
  logic [47:0] timer_compare_o;
  logic        timer_match;
  logic        timer_enable_q;
  logic        timer_clear_q;
  logic        timer_ack_q;
  logic        timer_cmp_we;
  logic [47:0] timer_compare_wdata;

  logic        timer_req_d;
  logic        timer_pulse;
  logic        timer_wr_pulse;

  assign timer_pulse    = timer_req && !timer_req_d;
  assign timer_wr_pulse = timer_pulse && timer_wr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      timer_req_d <= 1'b0;
    else
      timer_req_d <= timer_req;
  end

  besm6_timer #(.COUNT_W(48)) u_timer (
    .clk(clk),
    .rst(rst),
    .clear_i(timer_clear_q),
    .enable_i(timer_enable_q),
    .compare_we_i(timer_cmp_we),
    .compare_i(timer_compare_wdata),
    .compare_o(timer_compare_o),
    .count_o(timer_count),
    .match_o(timer_match),
    .irq_ack_i(timer_ack_q),
    .irq_o(timer_irq)
  );

  // ---------------------------------------------------------------------
  // Request-window adapters.  The bridge holds req_o and its payload until
  // done_i, so one-cycle write pulses are derived from the req rising edge and
  // done_i is returned combinationally in that same held-request cycle.
  // ---------------------------------------------------------------------
  always_comb begin
    uart_done  = uart_req;
    timer_done = timer_req;

    uart_rdata  = 48'd0;
    timer_rdata = 48'd0;

    case (uart_addr)
      8'h00: uart_rdata = {32'd0, uart_baud_q};
      8'h04: uart_rdata = {40'd0, uart_tx_data_q};
      8'h0C: uart_rdata = {43'd0, uart_status_csr};
      8'h10: uart_rdata = {40'd0, uart_rx_data_q};
      default: uart_rdata = 48'd0;
    endcase

    case (timer_addr)
      8'h00: timer_rdata = timer_count;
      8'h08: timer_rdata = timer_compare_o;
      8'h18: timer_rdata = {45'd0, timer_irq, timer_match, timer_enable_q};
      default: timer_rdata = 48'd0;
    endcase

    uart_tx_start       = uart_wr_pulse && (uart_addr == 8'h08) &&
                          uart_wdata[0];
    uart_clear          = uart_wr_pulse && (uart_addr == 8'h14) &&
                          uart_wdata[0];

    timer_cmp_we        = timer_wr_pulse && (timer_addr == 8'h08);
    timer_compare_wdata = timer_wdata;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      uart_baud_q    <= 16'd16;
      uart_tx_data_q <= 8'd0;
      uart_rx_data_q <= 8'd0;
      uart_rx_valid_q <= 1'b0;
      timer_enable_q <= 1'b0;
      timer_clear_q  <= 1'b0;
      timer_ack_q    <= 1'b0;
    end else begin
      // Control pulses are one cycle wide.
      timer_clear_q <= 1'b0;
      timer_ack_q   <= 1'b0;

      if (uart_wr_pulse) begin
        case (uart_addr)
          8'h00: uart_baud_q    <= uart_wdata[15:0];
          8'h04: uart_tx_data_q <= uart_wdata[7:0];
          default: ;
        endcase
      end

      if (uart_clear) begin
        uart_rx_data_q  <= 8'd0;
        uart_rx_valid_q <= 1'b0;
      end else if (uart_rx_valid) begin
        uart_rx_data_q  <= uart_rx_data;
        uart_rx_valid_q <= 1'b1;
      end else if (uart_rd_pulse && (uart_addr == 8'h10)) begin
        uart_rx_valid_q <= 1'b0;
      end

      if (timer_wr_pulse && (timer_addr == 8'h10)) begin
        timer_enable_q <= timer_wdata[0];
        timer_clear_q  <= timer_wdata[1];
        timer_ack_q    <= timer_wdata[2];
      end
    end
  end

  // ---------------------------------------------------------------------
  // CPU/memory SoC slice.  Its service/DMA port is idle; guest MMIO will
  // eventually drive the system-bus master above from the extracode path.
  // ---------------------------------------------------------------------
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
    .boot_ov_hit_o(),
    .boot_ov_rdata_o(),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .service_req_i(1'b0),
    .service_write_i(1'b0),
    .service_addr_i(24'd0),
    .service_wdata_i(48'd0),
    .service_be_i(6'd0),
    .service_size_i(2'd0),
    .service_ready_o(),
    .service_rdata_o(),
    .service_error_o(),

    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),

    .dram_refresh_busy_i(dram_refresh_busy_i),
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

    // The bridge aggregate is SoC IRQ source 0 and supplies the vector base.
    .irq_src_i({7'd0, bridge_irq}),
    .irq_mask_i(irq_mask_i),
    .irq_vector_base_i(bridge_irq_vector),
    .irq_ack_o(irq_ack_o),
    .irq_pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o),
    .irq_vector_o(irq_vector_o),
    .irq_supervisor_o(irq_supervisor_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),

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

    .commit_o(cpu_commit_o),
    .halt_o(cpu_halt_o),
    .trap_o(cpu_trap_o),
    .unsupported_o(cpu_unsupported_o),
    .valid_o(),
    .hold_o(),
    .retired_o(),
    .opcode_o(),
    .stage_o(),
    .a_o(),
    .y_o(),
    .r_o(),
    .k_o(cpu_k_o),
    .h_o(cpu_h_o),
    .c_o(),
    .c_active_o(),
    .ea_o(),
    .effective_addr_o(),
    .m_flat_o()
  );

endmodule

`endif  // BESM6_SOC_PERIPH_TOP_SV
