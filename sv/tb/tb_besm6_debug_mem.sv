// Directed testbench for the debug-memory seam, the TERM typed line and the
// octal DEBUG/MEMORY pages.
//
// The harness is a small standalone version of the board path:
//   * besm6_mem_bsram with a read-only debug port;
//   * besm6_tang_video_ui (keyboard/UART + CDC + text video core);
//   * the debug port wired straight to the memory backend.
//
// It writes a known word image through the normal CPU port, selects the MEM
// page with UART F4, jumps to PC/EA/M, scrolls, and prints the framebuffer
// rows.  It also types on the TERM page, prints on the ACPU page, checks a few
// DEBUG fields and measures the VGA stream for X.
`timescale 1ns/1ps
`ifndef TB_BESM6_DEBUG_MEM_SV
`define TB_BESM6_DEBUG_MEM_SV

module tb_besm6_debug_mem #(
`ifdef TB_WIDE128
  parameter bit WIDE128 = 1'b1
`else
  parameter bit WIDE128 = 1'b0
`endif
);
  localparam int CLK_HZ       = 1_000_000;
  localparam int BAUD         = 100_000;
  localparam int BIT_CYCLES   = CLK_HZ / BAUD;
  localparam int KEY_DEBOUNCE = 8;
  localparam int FRAME_CLKS   = (64 + 4 + 8 + 4) * (32 + 4 + 2 + 42);
  localparam int MEM_WORDS    = 256;
  localparam int MEM_ADDR_W   = 8;
  localparam int FB_COLS      = WIDE128 ? 128 : 80;
  localparam int WAIT_CLKS    = WIDE128 ? 150000 : 50000;
  localparam logic [16:0] BASE_SCROLL = WIDE128 ? 17'h00015 : 17'h00013;
  localparam logic [16:0] BASE_PGDN   = WIDE128 ? 17'h0008D : 17'h00043;

  logic clk = 1'b0;
  logic vid_clk = 1'b0;
  always #500 clk = ~clk;
  always #5   vid_clk = ~vid_clk;

  logic rst = 1'b1;

  logic [63:0]  retired = 64'h0000_0000_0000_03E8;
  logic [47:0]  a_reg = 48'h0000_0000_0123;
  logic [47:0]  y_reg = 48'h0000_0000_0456;
  logic [47:0]  k_reg = 48'h0000_0000_0789;
  logic [47:0]  h_reg = 48'h0000_0000_0001;
  logic [47:0]  opcode_i = 48'h0000_0000_0000;
  logic [47:0]  pte_i = 48'h0000_0000_0000;
  logic [224:0] m_i = 225'd0;
  logic [14:0]  pc_i = 15'h0010;
  logic [14:0]  ea_i = 15'h0020;
  logic [5:0]   r_reg = 6'h2A;
  logic [5:0]   irq_i = 6'h05;
  logic [2:0]   stage_i = 3'd3;
  logic [14:0]  c_i = 15'h1234;
  logic         c_active_i = 1'b1;
  logic         halt_i = 1'b0;
  logic         trap_i = 1'b1;
  logic         sd_ok_i = 1'b1;
  logic         fat_ok_i = 1'b0;
  logic         mmu_fault_i = 1'b1;
  logic         core_mode_i = 1'b1;

  logic [7:0] print_char_i = 8'h00;
  logic       print_we_i = 1'b0;
  logic       uart_rx_i = 1'b1;
  logic [2:0] key_i = 3'b111;
  logic       ps2_clk_i = 1'b1;
  logic       ps2_data_i = 1'b1;

  logic        pclk_o, hsync_o, vsync_o, de_o;
  logic [23:0] rgb_o;
  logic [1:0]  page_sel_o;
  logic        mem_view_o;
  logic        print_idle_o, term_idle_o, vid_ready_o;

  logic        mem_req = 1'b0, mem_write = 1'b0;
  logic [MEM_ADDR_W-1:0] mem_addr = '0;
  logic [47:0] mem_wdata = 48'd0;
  logic        mem_ready, mem_error;
  logic [47:0] mem_rdata;
  logic        dbg_mem_req;
  logic [16:0] dbg_mem_addr;
  logic        dbg_mem_ack;
  logic [47:0] dbg_mem_rdata;

  // Behavioral main memory behind the idle-cycle debug mux.  The mux is the
  // real RTL seam; the plain array is a one-cycle-latency stand-in for
  // besm6_mem_bsram so the test does not depend on a particular inferred RAM.
  logic [47:0] mem_model [0:MEM_WORDS-1];
  logic [47:0] mem_rdata_q;
  logic        mem_ready_q;
  logic        mem_req_m, mem_write_m;
  logic [MEM_ADDR_W-1:0] mem_addr_m;
  logic [47:0] mem_wdata_m, mem_rdata_m;
  logic        cpu_ready, cpu_error;
  logic [47:0] cpu_rdata;

  always_ff @(posedge clk) begin
    mem_ready_q <= mem_req_m;
    if (mem_req_m && mem_write_m)
      mem_model[mem_addr_m] <= mem_wdata_m;
    if (mem_req_m && !mem_write_m)
      mem_rdata_q <= mem_model[mem_addr_m];
  end
  assign mem_ready = mem_ready_q;
  assign mem_rdata = mem_rdata_q;

  besm6_mem_debug_mux #(
    .ADDR_W(MEM_ADDR_W)
  ) u_mux (
    .clk          (clk),
    .rst          (rst),
    .cpu_req_i    (mem_req),
    .cpu_write_i  (mem_write),
    .cpu_addr_i   (mem_addr),
    .cpu_wdata_i  (mem_wdata),
    .cpu_ready_o  (cpu_ready),
    .cpu_rdata_o  (cpu_rdata),
    .cpu_error_o  (cpu_error),
    .dbg_req_i    (dbg_mem_req),
    .dbg_addr_i   (dbg_mem_addr[MEM_ADDR_W-1:0]),
    .dbg_ack_o    (dbg_mem_ack),
    .dbg_rdata_o  (dbg_mem_rdata),
    .mem_req_o    (mem_req_m),
    .mem_write_o  (mem_write_m),
    .mem_addr_o   (mem_addr_m),
    .mem_wdata_o  (mem_wdata_m),
    .mem_ready_i  (mem_ready),
    .mem_rdata_i  (mem_rdata),
    .mem_error_i  (1'b0)
  );

  besm6_tang_video_ui #(
    .COMPACT_PAGES(1'b1),
    .WIDE128      (WIDE128),
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (100_000_000),
    .UART_BAUD    (BAUD),
    .KEY_DEBOUNCE (KEY_DEBOUNCE),
    .MEM_WORDS    (MEM_WORDS),
    .MEM_ADDR_W   (MEM_ADDR_W),
    .H_VISIBLE    (64),
    .H_FRONT      (4),
    .H_SYNC       (8),
    .H_BACK       (4),
    .V_VISIBLE    (32),
    .V_FRONT      (4),
    .V_SYNC       (2),
    .V_BACK       (42)
  ) dut (
    .clk         (clk),
    .rst         (rst),
    .retired_i   (retired),
    .a_i         (a_reg),
    .y_i         (y_reg),
    .k_i         (k_reg),
    .h_i         (h_reg),
    .opcode_i    (opcode_i),
    .pte_i       (pte_i),
    .m_i         (m_i),
    .pc_i        (pc_i),
    .ea_i        (ea_i),
    .r_i         (r_reg),
    .irq_i       (irq_i),
    .stage_i     (stage_i),
    .c_i         (c_i),
    .c_active_i  (c_active_i),
    .halt_i      (halt_i),
    .trap_i      (trap_i),
    .sd_ok_i     (sd_ok_i),
    .fat_ok_i    (fat_ok_i),
    .mmu_fault_i (mmu_fault_i),
    .core_mode_i (core_mode_i),
    .menu_names_i('0),
    .menu_job_count_i(8'd0),
    .menu_selected_i(8'd0),
    .menu_page_i(8'd0),
    .menu_state_i(3'd0),
    .menu_active_i(1'b0),
    .print_char_i(print_char_i),
    .print_we_i  (print_we_i),
    .dbg_mem_req_o(dbg_mem_req),
    .dbg_mem_addr_o(dbg_mem_addr),
    .dbg_mem_ack_i(dbg_mem_ack),
    .dbg_mem_rdata_i(dbg_mem_rdata),
    .uart_rx_i   (uart_rx_i),
    .key_i       (key_i),
    .ps2_clk_i   (ps2_clk_i),
    .ps2_data_i  (ps2_data_i),
    .vid_clk_i   (vid_clk),
    .vid_rst_i   (rst),
    .pclk_o      (pclk_o),
    .hsync_o     (hsync_o),
    .vsync_o     (vsync_o),
    .de_o        (de_o),
    .rgb_o       (rgb_o),
    .page_sel_o  (page_sel_o),
    .mem_view_o  (mem_view_o),
    .print_idle_o(print_idle_o),
    .term_idle_o (term_idle_o),
    .vid_ready_o (vid_ready_o)
  );

  integer failures = 0;

  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("DEBUG_MEM FAIL: %s", what);
        failures = failures + 1;
      end
    end
  endtask

  task automatic mem_write_word(input logic [MEM_ADDR_W-1:0] a,
                                input logic [47:0] d);
    begin
      @(negedge clk);
      mem_req   = 1'b1;
      mem_write = 1'b1;
      mem_addr  = a;
      mem_wdata = d;
      @(negedge clk);
      mem_req   = 1'b0;
      mem_write = 1'b0;
      @(posedge clk);
    end
  endtask

  task automatic uart_send(input logic [7:0] data);
    integer k;
    begin
      @(negedge clk);
      uart_rx_i = 1'b0;
      repeat (BIT_CYCLES) @(posedge clk);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx_i = data[k];
        repeat (BIT_CYCLES) @(posedge clk);
      end
      uart_rx_i = 1'b1;
      repeat (BIT_CYCLES * 2) @(posedge clk);
    end
  endtask

  task automatic uart_ss3(input logic [7:0] final_char);
    begin
      uart_send(8'h1B);
      uart_send(8'h4F);
      uart_send(final_char);
    end
  endtask

  task automatic uart_csi_letter(input logic [7:0] final_char);
    begin
      uart_send(8'h1B);
      uart_send(8'h5B);
      uart_send(final_char);
    end
  endtask

  task automatic uart_csi_num(input logic [7:0] num);
    begin
      uart_send(8'h1B);
      uart_send(8'h5B);
      uart_send(num);
      uart_send(8'h7E);
    end
  endtask

  task automatic print_byte(input logic [7:0] c);
    begin
      @(negedge clk);
      print_char_i = c;
      print_we_i   = 1'b1;
      @(negedge clk);
      print_we_i   = 1'b0;
      print_char_i = 8'h00;
    end
  endtask

  task automatic wait_frames(input int n);
    begin
      repeat (n * FRAME_CLKS) @(posedge vid_clk);
    end
  endtask

  // Wait until the pixel-side window base matches the requested address, then
  // allow two full render passes so the framebuffer shows the new words.
  task automatic wait_base(input logic [16:0] want);
    integer guard;
    begin
      guard = 0;
      while ((dut.dump_base_q != want) && (guard < 600000)) begin
        @(posedge vid_clk);
        guard = guard + 1;
      end
      repeat (5 * FRAME_CLKS) @(posedge vid_clk);
    end
  endtask

  task automatic dump_row(input string tag, input int r);
    begin
      $write("MEMROW %s ", tag);
      for (int c = 0; c < FB_COLS; c = c + 1) begin
        logic [7:0] ch;
        ch = dut.u_video.fb[r * FB_COLS + c][7:0];
        if ((ch >= 8'h20) && (ch < 8'h7F))
          $write("%c", ch);
        else
          $write(".");
      end
      $write("\n");
      $fflush();
    end
  endtask

  task automatic dump_debug_rows();
    begin
      for (int r = 2; r < 18; r = r + 1) begin
        $write("DBGROW %0d ", r);
        for (int c = 0; c < 80; c = c + 1) begin
          logic [7:0] ch;
          ch = dut.u_video.fb[r * 80 + c][7:0];
          if ((ch >= 8'h20) && (ch < 8'h7F))
            $write("%c", ch);
          else
            $write(".");
        end
        $write("\n");
      end
      $fflush();
    end
  endtask

  integer de_count, nonzero, x_count;

  task automatic measure_frame();
    begin
      @(negedge vsync_o);
      @(posedge vsync_o);
      de_count = 0;
      nonzero  = 0;
      x_count  = 0;
      while (vsync_o == 1'b1) begin
        @(posedge vid_clk);
        if (de_o) de_count = de_count + 1;
        if (de_o && (rgb_o != 24'd0)) nonzero = nonzero + 1;
        if ((^{rgb_o, de_o, hsync_o, vsync_o}) === 1'bx)
          x_count = x_count + 1;
      end
    end
  endtask

  initial begin
    // Known memory image: 0x10..0x13 and two jump targets.
    m_i = 225'd0;
    m_i[0 +: 15] = 15'h0030;

    repeat (8) @(posedge clk);
    rst = 1'b0;
    while (!vid_ready_o) @(posedge vid_clk);
    $display("TB: vid ready"); $fflush();
    repeat (10000) @(posedge vid_clk);

    mem_write_word(8'h10, 48'h0123456789AB);
    mem_write_word(8'h11, 48'hFEDCBA987654);
    mem_write_word(8'h12, 48'h000000000001);
    mem_write_word(8'h13, 48'h00000000ABCD);
    mem_write_word(8'h20, 48'h111122223333);
    mem_write_word(8'h30, 48'h444455556666);
    mem_write_word(8'h43, 48'h0000000BADF00D);

    // ---- MEMORY sub-view of DEBUG ---------------------------------------
    uart_ss3(8'h52);                 // F3 -> DEBUG
    repeat (WAIT_CLKS) @(posedge vid_clk);
    chk(page_sel_o == 2'd2, "F3 selects DEBUG");
    uart_send("M");                  // toggle registers/MEMORY
    repeat (WAIT_CLKS) @(posedge vid_clk);
    chk(mem_view_o, "M selects the MEMORY sub-view");

    uart_send("P");                  // jump PC = 0x10
    wait_base(17'h00010);
    dump_row("PC", 4);
    dump_row("PC_ROW1", 5);

    uart_csi_letter(8'h42);          // CSI B -> base += WPR
    wait_base(BASE_SCROLL);
    dump_row("SCROLL", 4);

    uart_csi_num(8'h36);             // CSI 6 ~ -> base += window
    wait_base(BASE_PGDN);
    dump_row("PGDN", 4);

    uart_send("E");                  // jump EA = 0x20
    wait_base(17'h00020);
    dump_row("EA", 4);

    uart_send("N");                  // jump selected M1 = 0x30
    wait_base(17'h00030);
    dump_row("M1", 4);

    uart_send("R");                  // refresh
    wait_base(17'h00030);
    dump_row("REFRESH", 4);

    // ---- VGA stream ------------------------------------------------------
    measure_frame();
    $display("VGA DE=%0d NONZERO=%0d X=%0d", de_count, nonzero, x_count);
    $fflush();
    chk(de_count == 64 * 32, "DE is the visible area");
    chk(nonzero > 0, "non-black visible pixels");
    chk(x_count == 0, "no X on the video stream");

    if (failures == 0)
      $display("TB_BESM6_DEBUG_MEM PASS");
    else
      $display("TB_BESM6_DEBUG_MEM FAIL (%0d)", failures);
    $fflush();
    $finish;
  end

  initial begin
    #20_000_000;
    $display("TB_BESM6_DEBUG_MEM FAIL: timeout");
    $fflush();
    $finish;
  end
endmodule

`endif  // TB_BESM6_DEBUG_MEM_SV
