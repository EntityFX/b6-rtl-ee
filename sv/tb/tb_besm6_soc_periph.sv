// tb_besm6_soc_periph -- directed integration test for the peripheral SoC top.
//
// Program (simple enough for the CPU to take an interrupt):
//   0x200: UJ 0x200       self-loop, one retire per iteration
//   0x141: IJ reg=3       IRQ handler; the IRQ vector field is 9 bits
//
// Coverage through the exposed system-bus master port:
//   * bridge CSR identity: debug ID, IRQ mask/vector base;
//   * bridge's own timer CSR (compare/enable/sticky status/ack);
//   * bridge's own UART CSR (baud/TX/status busy->ready);
//   * the REAL UART request window: baud, TX data, start, status, serial
//     frame capture (tx pin) and a TX->RX loopback read of the same byte;
//   * the REAL timer request window: count/compare/control/status;
//   * the real timer compare IRQ -> bridge irq_src_i[0] -> bridge aggregate ->
//     soc_top irq_src_i[0] -> CPU: one irq_ack_o with vector 0x141, handler
//     entry (K=0x141, supervisor=1), IJ return to 0x200, then pending clear.
//
// Final line is "TB_BESM6_SOC_PERIPH PASS ..." or "... FAIL ...".
`timescale 1ns/1ps

module tb_besm6_soc_periph;

  localparam logic [23:0] IRQ    = 24'hFF0100;
  localparam logic [23:0] TIMCSR = 24'hFF0300;
  localparam logic [23:0] UARTCSR = 24'hFF0400;
  localparam logic [23:0] DBG    = 24'hFF0500;
  localparam logic [23:0] UPORT  = 24'hFF0B00;
  localparam logic [23:0] TPORT  = 24'hFF0C00;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  integer errors = 0;
  integer cases  = 0;
  integer cycles = 0;
  integer commits = 0;
  integer ack_count = 0;
  integer i;

  logic        entered_handler;
  logic        returned;
  logic        ack_supervisor;
  logic [8:0]  ack_vector;
  logic [14:0] ack_k;
  logic [7:0]  cap_byte;

  // CPU / boot.
  logic        clear_i;
  logic        privileged_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;
  logic        boot_overlay_en_i;
  logic        boot_copy_start_i;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;

  // Refresh and SRAM.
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

  // DRAM hooks.
  logic        dram_refresh_busy_i;
  logic [8:0]  page_index_o;
  logic        page_fault_o;
  logic        write_error_o;

  // System-bus master port.
  logic        sys_req_i;
  logic        sys_write_i;
  logic [23:0] sys_addr_i;
  logic [47:0] sys_wdata_i;
  logic [5:0]  sys_be_i;
  logic [1:0]  sys_size_i;
  logic        sys_ready_o;
  logic [47:0] sys_rdata_o;
  logic        sys_error_o;

  // UART pins.
  logic        uart_tx_o;
  logic        uart_rx_i;

  // IRQ boundary and bridge observation.
  logic [7:0]  irq_mask_i;
  logic        irq_ack_o;
  logic [7:0]  irq_pending_o;
  logic [2:0]  irq_index_o;
  logic        irq_valid_o;
  logic [8:0]  irq_vector_o;
  logic        irq_supervisor_o;
  logic [14:0] irq_return_k_o;
  logic        irq_return_h_o;
  logic        periph_irq_o;
  logic [8:0]  periph_irq_vector_o;
  logic [3:0]  periph_sel_o;
  logic        periph_busy_o;

  // CPU visibility.
  logic        cpu_commit_o;
  logic        cpu_halt_o;
  logic        cpu_trap_o;
  logic        cpu_unsupported_o;
  logic [14:0] cpu_k_o;
  logic        cpu_h_o;

  // Extracode/service boundary.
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

  logic [47:0] mem [0:32767];
  logic        sram_ready_q;

  // ---------------------------------------------------------------------
  // SRAM model (same one-cycle handshake as the other SoC testbenches).
  // ---------------------------------------------------------------------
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

  // Minimal extracode stand-in: acknowledge non-vector extracodes.  The IRQ
  // return path still wins at RETIRE for IJ reg=3 (mirrors tb_besm6_soc_irq).
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      xc_done_i <= 1'b0;
    else if (!xc_vector_i && xc_req_o)
      xc_done_i <= 1'b1;
    else
      xc_done_i <= 1'b0;
  end

  // UART serial loopback: the transmit pin is also the receive input.
  assign uart_rx_i = uart_tx_o;

  // ---------------------------------------------------------------------
  // DUT.
  // ---------------------------------------------------------------------
  besm6_soc_periph_top dut (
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

    .dram_refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o),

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

    .irq_mask_i(irq_mask_i),
    .irq_ack_o(irq_ack_o),
    .irq_pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o),
    .irq_vector_o(irq_vector_o),
    .irq_supervisor_o(irq_supervisor_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),

    .periph_irq_o(periph_irq_o),
    .periph_irq_vector_o(periph_irq_vector_o),
    .periph_sel_o(periph_sel_o),
    .periph_busy_o(periph_busy_o),

    .cpu_commit_o(cpu_commit_o),
    .cpu_halt_o(cpu_halt_o),
    .cpu_trap_o(cpu_trap_o),
    .cpu_unsupported_o(cpu_unsupported_o),
    .cpu_k_o(cpu_k_o),
    .cpu_h_o(cpu_h_o),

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
    .xc_vector_i(xc_vector_i)
  );

  // ---------------------------------------------------------------------
  // Checks and system-bus transactions.
  // ---------------------------------------------------------------------
  task automatic chk(input logic cond, input string msg);
    begin
      if (!cond) begin
        errors = errors + 1;
        $display("PERIPH_TOP_FAIL %s cases=%0d cycles=%0d commits=%0d ack=%0d K=%0o",
                 msg, cases, cycles, commits, ack_count, cpu_k_o);
      end
    end
  endtask

  task automatic bus_xfer(
      input  logic        wr,
      input  logic [23:0] a,
      input  logic [47:0] wd,
      input  logic [5:0]  wbe,
      input  logic [1:0]  wsz,
      output logic [47:0] rd,
      output logic        err);
    begin
      @(negedge clk);
      sys_req_i   = 1'b1;
      sys_write_i = wr;
      sys_addr_i  = a;
      sys_wdata_i = wd;
      sys_be_i    = wbe;
      sys_size_i  = wsz;

      @(posedge clk);
      #1;
      while (!sys_ready_o) begin
        @(posedge clk);
        #1;
      end
      rd  = sys_rdata_o;
      err = sys_error_o;

      @(negedge clk);
      sys_req_i = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic rd_chk(
      input logic [23:0] a,
      input logic [5:0]  wbe,
      input logic [1:0]  wsz,
      input logic [47:0] exp,
      input logic        exp_err,
      input string       msg);
    logic [47:0] d;
    logic        e;
    begin
      cases = cases + 1;
      bus_xfer(1'b0, a, 48'd0, wbe, wsz, d, e);
      chk(e == exp_err, msg);
      if (!exp_err)
        chk(d == exp, msg);
    end
  endtask

  task automatic wr_chk(
      input logic [23:0] a,
      input logic [47:0] wd,
      input logic [5:0]  wbe,
      input logic [1:0]  wsz,
      input logic        exp_err,
      input string       msg);
    logic [47:0] d;
    logic        e;
    begin
      cases = cases + 1;
      bus_xfer(1'b1, a, wd, wbe, wsz, d, e);
      chk(e == exp_err, msg);
    end
  endtask

  // Capture one 8N1 byte on the real UART tx pin.  The test programs a
  // divider of 16, so 1.5 bit periods is 24 clocks and each following bit is
  // 16 clocks apart.
  task automatic capture_uart_byte(output logic [7:0] b);
    integer j;
    begin
      @(negedge uart_tx_o);
      repeat (24) @(posedge clk);
      #1;
      for (j = 0; j < 8; j = j + 1) begin
        b[j] = uart_tx_o;
        if (j != 7) begin
          repeat (16) @(posedge clk);
          #1;
        end
      end
    end
  endtask

  // Counters and IRQ entry/return observations.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      commits         <= 0;
      ack_count       <= 0;
      entered_handler <= 1'b0;
      returned        <= 1'b0;
      ack_vector      <= 9'd0;
      ack_k           <= 15'd0;
      ack_supervisor  <= 1'b0;
    end else begin
      if (cpu_commit_o)
        commits <= commits + 1;

      if (irq_ack_o) begin
        ack_count      <= ack_count + 1;
        ack_vector     <= irq_vector_o;
        ack_k          <= cpu_k_o;
        ack_supervisor <= irq_supervisor_o;
      end

      if (irq_supervisor_o && (cpu_k_o == 15'o501))
        entered_handler <= 1'b1;
      if (entered_handler && !irq_supervisor_o && (cpu_k_o == 15'o1000))
        returned <= 1'b1;
    end
  end

  always_ff @(posedge clk) begin
    if (!rst)
      cycles <= cycles + 1;
  end

  initial begin
    #200000;
    $display("TB_BESM6_SOC_PERIPH FAIL timeout cycles=%0d commits=%0d ack=%0d K=%0o",
             cycles, commits, ack_count, cpu_k_o);
    $finish;
  end

  logic [47:0] d;
  logic        e;

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;

    // UJ 0x200 in both halves (long opcode 72, reg=0, address 0x200).
    mem[15'h0200] = 48'h0C02000C0200;
    // IJ reg=3: long opcode 74, reg=3.  The IRQ return path owns K/H at RETIRE.
    mem[15'h0141] = 48'h3D0000000000;

    clear_i              = 1'b0;
    privileged_i         = 1'b0;
    boot_load_i          = 1'b0;
    boot_k_i             = 15'o1000;  // 0x200
    boot_h_i             = 1'b0;
    boot_overlay_en_i    = 1'b0;
    boot_copy_start_i    = 1'b0;
    refresh_req_i        = 1'b0;

    dram_refresh_busy_i  = 1'b0;

    sys_req_i            = 1'b0;
    sys_write_i          = 1'b0;
    sys_addr_i           = 24'd0;
    sys_wdata_i          = 48'd0;
    sys_be_i             = 6'd0;
    sys_size_i           = 2'd0;

    irq_mask_i           = 8'hFF;     // top-level SoC mask: source 0 visible
    xc_a_i               = 48'd0;
    xc_a_we_i            = 1'b0;
    xc_r_i               = 6'd0;
    xc_r_we_i            = 1'b0;
    xc_halt_i            = 1'b0;
    xc_trap_i            = 1'b0;
    xc_unsupported_i     = 1'b0;
    xc_vector_i          = 1'b0;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;

    @(negedge clk);
    chk(!sys_ready_o && !sys_error_o, "system bus idle after reset");
    chk(uart_tx_o == 1'b1, "UART tx idle high");
    chk(!irq_valid_o && !periph_irq_o, "no IRQ after reset");
    chk(periph_sel_o == 4'd0 && !periph_busy_o, "bridge idle after reset");

    // =====================================================================
    // Bridge CSR identity over the exposed system bus.
    // =====================================================================
    rd_chk(DBG + 24'h00, 6'h3F, 2'd0, 48'hB6B6_0000_0001, 1'b0,
           "bridge debug ID via system bus");

    // =====================================================================
    // Bridge CSR IRQ configuration: per-source mask and vector base.
    // =====================================================================
    wr_chk(IRQ + 24'h00, 48'h01, 6'h3F, 2'd0, 1'b0, "bridge irq mask write");
    rd_chk(IRQ + 24'h00, 6'h3F, 2'd0, 48'h01, 1'b0, "bridge irq mask readback");
    wr_chk(IRQ + 24'h02, 48'h141, 6'h3F, 2'd0, 1'b0,
           "bridge irq vector base write");
    rd_chk(IRQ + 24'h02, 6'h3F, 2'd0, 48'h141, 1'b0,
           "bridge irq vector base readback");

    // =====================================================================
    // Bridge's own timer CSR (independent of the real timer instance).
    // =====================================================================
    wr_chk(TIMCSR + 24'h01, 48'd3, 6'h3F, 2'd0, 1'b0,
           "bridge timer compare write");
    rd_chk(TIMCSR + 24'h01, 6'h3F, 2'd0, 48'd3, 1'b0,
           "bridge timer compare readback");
    wr_chk(TIMCSR + 24'h02, 48'h1, 6'h1, 2'd2, 1'b0, "bridge timer enable");
    repeat (8) @(negedge clk);
    bus_xfer(1'b0, TIMCSR + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && d[2] && d[0], "bridge timer sticky IRQ and enable");
    wr_chk(TIMCSR + 24'h02, 48'h5, 6'h1, 2'd2, 1'b0,
           "bridge timer IRQ ack while enabled");
    rd_chk(TIMCSR + 24'h03, 6'h3F, 2'd0, 48'h1, 1'b0,
           "bridge timer IRQ cleared, still enabled");
    wr_chk(TIMCSR + 24'h02, 48'h0, 6'h1, 2'd2, 1'b0, "bridge timer disable");

    // =====================================================================
    // Bridge's own UART CSR (register/status model).
    // =====================================================================
    wr_chk(UARTCSR + 24'h00, 48'd16, 6'h3F, 2'd0, 1'b0,
           "bridge uart baud write");
    rd_chk(UARTCSR + 24'h00, 6'h3F, 2'd0, 48'd16, 1'b0,
           "bridge uart baud readback");
    wr_chk(UARTCSR + 24'h01, 48'h5A, 6'h1, 2'd2, 1'b0,
           "bridge uart tx write");
    rd_chk(UARTCSR + 24'h01, 6'h3F, 2'd0, 48'h5A, 1'b0,
           "bridge uart tx readback");
    bus_xfer(1'b0, UARTCSR + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && d[1] && !d[0], "bridge uart tx busy after write");
    repeat (20) @(negedge clk);
    rd_chk(UARTCSR + 24'h03, 6'h3F, 2'd0, 48'h1, 1'b0,
           "bridge uart tx ready after busy");

    // =====================================================================
    // Real UART through the 0xFF0B00 request window.
    // =====================================================================
    wr_chk(UPORT + 24'h00, 48'd16, 6'h3F, 2'd0, 1'b0,
           "real uart baud write");
    rd_chk(UPORT + 24'h00, 6'h3F, 2'd0, 48'd16, 1'b0,
           "real uart baud readback");

    wr_chk(UPORT + 24'h04, 48'hA5, 6'h1, 2'd2, 1'b0,
           "real uart tx data write");
    rd_chk(UPORT + 24'h04, 6'h3F, 2'd0, 48'hA5, 1'b0,
           "real uart tx data readback");

    bus_xfer(1'b0, UPORT + 24'h0C, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && d[0] && !d[1], "real uart ready before start");

    fork
      capture_uart_byte(cap_byte);
      begin
        wr_chk(UPORT + 24'h08, 48'h1, 6'h1, 2'd2, 1'b0,
               "real uart tx start");
        bus_xfer(1'b0, UPORT + 24'h0C, 48'd0, 6'h3F, 2'd0, d, e);
        cases = cases + 1;
        chk(!e && d[1] && !d[0], "real uart busy during frame");
      end
    join

    cases = cases + 1;
    chk(cap_byte == 8'hA5, "real uart serial frame carries 0xA5");

    // The loopback receiver finishes a little after the last data-bit sample.
    repeat (40) @(negedge clk);
    bus_xfer(1'b0, UPORT + 24'h0C, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && d[0] && !d[1] && d[2] && !d[3],
        "real uart ready with loopback rx_valid");

    rd_chk(UPORT + 24'h10, 6'h3F, 2'd0, 48'hA5, 1'b0,
           "real uart loopback rx data");
    bus_xfer(1'b0, UPORT + 24'h0C, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && !d[2], "real uart rx_valid clears on read");

    // =====================================================================
    // Real timer through the 0xFF0C00 request window.
    // =====================================================================
    wr_chk(TPORT + 24'h10, 48'h2, 6'h1, 2'd2, 1'b0, "real timer clear");
    rd_chk(TPORT + 24'h00, 6'h3F, 2'd0, 48'd0, 1'b0,
           "real timer count cleared");
    wr_chk(TPORT + 24'h08, 48'd200, 6'h3F, 2'd0, 1'b0,
           "real timer compare write");
    rd_chk(TPORT + 24'h08, 6'h3F, 2'd0, 48'd200, 1'b0,
           "real timer compare readback");
    wr_chk(TPORT + 24'h10, 48'h1, 6'h1, 2'd2, 1'b0, "real timer enable");

    // Let the counter pass the compare value.  The IRQ is sticky, so the
    // exact read time does not matter.
    repeat (240) @(negedge clk);
    bus_xfer(1'b0, TPORT + 24'h18, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && d[2] && d[0], "real timer compare IRQ and enable status");

    // The timer IRQ has now been edge-latched by the bridge.
    rd_chk(IRQ + 24'h01, 6'h3F, 2'd0, 48'h01, 1'b0,
           "bridge pending bit for timer IRQ");
    cases = cases + 1;
    chk(periph_irq_o && (periph_irq_vector_o == 9'h141),
        "bridge aggregate IRQ visible at vector 0x141");

    // The CPU self-loop takes the interrupt once the SoC controller sees the
    // bridge line.  Wait for the acknowledge, then for the IJ return.
    wait (ack_count >= 1);
    repeat (6) @(posedge clk);

    cases = cases + 1;
    chk(ack_count == 1, "exactly one CPU IRQ acknowledge");
    cases = cases + 1;
    chk(ack_vector == 9'o501, "CPU IRQ vector is 0x141");
    cases = cases + 1;
    chk(ack_k == 15'o501, "CPU entered handler at 0x141");
    cases = cases + 1;
    chk(ack_supervisor, "handler entry activated supervisor");
    cases = cases + 1;
    chk(irq_return_k_o == 15'o1000, "saved return K is 0x200");

    wait (returned || (cycles > 6000));
    repeat (10) @(posedge clk);

    cases = cases + 1;
    chk(entered_handler, "CPU handler status observed");
    cases = cases + 1;
    chk(returned, "IJ reg=3 returned to 0x200");
    cases = cases + 1;
    chk(!irq_supervisor_o, "CPU left handler/supervisor mode");
    cases = cases + 1;
    chk(!cpu_trap_o && !cpu_unsupported_o, "no CPU trap/unsupported");

    // Clear the real timer IRQ, then the bridge pending bit, exactly as a
    // guest handler would through the MMIO CSR path.
    wr_chk(TPORT + 24'h10, 48'h4, 6'h1, 2'd2, 1'b0, "real timer IRQ ack");
    wr_chk(IRQ + 24'h01, 48'h1, 6'h3F, 2'd0, 1'b0,
           "bridge pending W1C");
    repeat (6) @(negedge clk);

    cases = cases + 1;
    chk(!periph_irq_o, "bridge aggregate IRQ deasserted");
    cases = cases + 1;
    chk(!irq_pending_o[0], "SoC IRQ pending cleared");
    bus_xfer(1'b0, TPORT + 24'h18, 48'd0, 6'h3F, 2'd0, d, e);
    cases = cases + 1;
    chk(!e && !d[2], "real timer sticky IRQ cleared");

    cases = cases + 1;
    chk(page_fault_o == 1'b0 && write_error_o == 1'b0,
        "no memory page/write error");

    // =====================================================================
    // Report.
    // =====================================================================
    repeat (2) @(negedge clk);
    if (errors == 0)
      $display("TB_BESM6_SOC_PERIPH PASS cases=%0d commits=%0d ack=%0d vector=%o",
               cases, commits, ack_count, ack_vector);
    else
      $display("TB_BESM6_SOC_PERIPH FAIL cases=%0d errors=%0d commits=%0d ack=%0d vector=%o K=%0o H=%0d entered=%0d returned=%0d",
               cases, errors, commits, ack_count, ack_vector, cpu_k_o,
               cpu_h_o, entered_handler, returned);
    $finish;
  end

endmodule
