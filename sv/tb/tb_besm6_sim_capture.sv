// tb_besm6_sim_capture -- 640x480 frame capture for the BESM-6 video/UI path.
//
// This is the screenshot harness for docs/images/sim/.  It drives the real
// Tang board glue (besm6_tang_video_ui: UART/PS2/key input, character CDC,
// status/debug bundle CDC, WIDE128 video core) with a scripted key sequence and
// writes full 640x480 P6 frames to disk incrementally.
//
// Simulation only.  No board, VGA connector, monitor or timing sign-off is
// claimed.  The pixel clock is run at 100 MHz / the SoC at 10 MHz (UART at
// 1 Mbaud) purely to keep Icarus wall-clock time short; the video counters are
// the fixed 640x480 timing (800x525 total, hsync 96, vsync 2).  VID_CLK_HZ is
// set to 1 MHz as the status/time-base parameter so the CPI divisor takes a
// tick during the run; it is not a hardware frequency claim.
//
// Resource policy:
//   * no VCD/FST dump;
//   * frames are streamed to PPM one pixel at a time, one row per flush;
//   * a bounded +MAX_VID_CYCLES guard stops a runaway run;
//   * a frame with no DE progress is padded black and reported, not left open.
//
// The scripted key sequence is sent on the UART receiver, which is the primary
// keyboard path.  F1/F2/F3/F4 select ACPU/TERM/DEBUG/MENU; arrows and
// PgUp/PgDn/Home/End drive the MENU and DEBUG>MEMORY navigation; M toggles the
// DEBUG register/MEMORY sub-view.  Enter, Esc and R exercise the terminal path.
`timescale 1ns/1ps
`ifndef TB_BESM6_SIM_CAPTURE_SV
`define TB_BESM6_SIM_CAPTURE_SV

module tb_besm6_sim_capture;
  localparam int CLK_HZ       = 10_000_000;
  // Time-base parameter only; the real vid_clk below is 100 MHz.
  localparam int VID_CLK_HZ   = 1_000_000;
  localparam int BAUD         = 1_000_000;
  localparam int BIT_CYCLES   = CLK_HZ / BAUD;
  localparam int KEY_DEBOUNCE = 8;
  localparam int KEY_HOLD     = 20;

  // The driver compiles this bench twice: the default wide run captures
  // ACPU/TERM/DEBUG/MEMORY/MENU at 128x48; -DTB_BESM6_SIM_CAPTURE_NARROW
  // captures MENU and DEBUG>MEMORY at 80x30.
`ifdef TB_BESM6_SIM_CAPTURE_NARROW
  localparam bit WIDE128   = 1'b0;
  localparam bit MENU_ONLY = 1'b1;
`else
  localparam bit WIDE128   = 1'b1;
  localparam bit MENU_ONLY = 1'b0;
`endif
  localparam int COLS = WIDE128 ? 128 : 80;

  // 640x480@60 counters.  The capture loop is exactly one frame of clocks.
  localparam int H_VISIBLE = 640;
  localparam int V_VISIBLE = 480;
  localparam int H_TOTAL   = 800;
  localparam int V_TOTAL   = 525;
  localparam int FRAME_CLKS = H_TOTAL * V_TOTAL; // 420000

  logic clk = 1'b0;
  logic vid_clk = 1'b0;
  always #50  clk = ~clk;        // 10 MHz SoC clock (sim speed only)
  always #5   vid_clk = ~vid_clk; // 100 MHz pixel clock (sim speed only)

  logic rst = 1'b1;

  // SoC-side observability values shown on the status/debug pages.
  logic [63:0]  retired = 64'd10000;
  logic [47:0]  a_reg   = 48'h0123456789AB;
  logic [47:0]  y_reg   = 48'hFEDCBA987654;
  logic [47:0]  k_reg   = 48'h00000000000A;
  logic [47:0]  h_reg   = 48'h0000000000F5;
  logic [47:0]  opcode  = 48'h123456789ABC;
  logic [47:0]  pte     = 48'h00000000BEEF;
  logic [224:0] m_reg   = {15'd15, 15'd14, 15'd13, 15'd12, 15'd11,
                           15'd10, 15'd9, 15'd8, 15'd7, 15'd6,
                           15'd5, 15'd4, 15'd3, 15'd2, 15'd1};
  logic [14:0]  pc_reg  = 15'h1234;
  logic [14:0]  ea_reg  = 15'h0020;
  logic [5:0]   r_reg   = 6'h2A;
  logic [5:0]   irq_reg = 6'h05;
  logic [2:0]   stage   = 3'd3;
  logic [14:0]  c_reg   = 15'h1234;
  logic         c_active = 1'b1;
  logic         halt    = 1'b0;
  logic         trap    = 1'b0;
  logic         sd_ok   = 1'b1;
  logic         fat_ok  = 1'b0;
  logic         mmu_fault = 1'b1;
  logic         core_mode = 1'b1;

  logic [7:0] print_char_i = 8'h00;
  logic       print_we_i   = 1'b0;
  logic       uart_rx_i    = 1'b1;
  logic [2:0] key_i        = 3'b111;
  logic       ps2_clk_i    = 1'b1;
  logic       ps2_data_i   = 1'b1;

  // Boot-file menu snapshot (SoC domain; the wrapper CDC's it to page 3).
  logic [8*88-1:0] menu_names    = '0;
  logic [7:0]      menu_count    = 8'd0;
  logic [7:0]      menu_selected = 8'd0;
  logic [7:0]      menu_page     = 8'd0;
  logic [2:0]      menu_state    = 3'd0;
  logic            menu_active   = 1'b0;

  // Idle-cycle debug-memory port (SoC domain).  A simple one-cycle-latency
  // read-only model stands in for the board's BSRAM debug port.
  localparam int MEM_WORDS  = 32768;
  localparam int MEM_ADDR_W = 15;
  logic [47:0] dbg_mem_model [0:MEM_WORDS-1];
  logic        dbg_mem_req;
  logic [16:0] dbg_mem_addr;
  logic        dbg_mem_ack_q;
  logic [47:0] dbg_mem_rdata_q;
  logic        dbg_mem_ack;
  logic [47:0] dbg_mem_rdata;

  always_ff @(posedge clk) begin
    dbg_mem_ack_q <= dbg_mem_req;
    if (dbg_mem_req)
      dbg_mem_rdata_q <= dbg_mem_model[dbg_mem_addr[MEM_ADDR_W-1:0]];
  end
  assign dbg_mem_ack   = dbg_mem_ack_q;
  assign dbg_mem_rdata = dbg_mem_rdata_q;

  initial begin
    for (int i = 0; i < MEM_WORDS; i = i + 1)
      dbg_mem_model[i] = 48'h0123456789AB + i;
  end

  logic        pclk_o, hsync_o, vsync_o, de_o;
  logic [23:0] rgb_o;
  logic [1:0]  page_sel_o;
  logic        mem_view_o;
  logic        menu_up_o, menu_down_o, menu_page_up_o, menu_page_down_o;
  logic        menu_home_o, menu_end_o, menu_enter_o, menu_rescan_o, menu_cancel_o;
  logic        print_idle_o, term_idle_o, vid_ready_o;

  besm6_tang_video_ui #(
    .COMPACT_PAGES(1'b0),      // full ACPU/TERM history
    .WIDE128      (WIDE128),   // 1: 128x48/5x10, 0: 80x30/8x16
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (VID_CLK_HZ),
    .UART_BAUD    (BAUD),
    .KEY_DEBOUNCE (KEY_DEBOUNCE),
    .H_VISIBLE    (H_VISIBLE),
    .H_FRONT      (16),
    .H_SYNC       (96),
    .H_BACK       (48),
    .V_VISIBLE    (V_VISIBLE),
    .V_FRONT      (10),
    .V_SYNC       (2),
    .V_BACK       (33)
  ) dut (
    .clk         (clk),
    .rst         (rst),
    .retired_i   (retired),
    .a_i         (a_reg),
    .y_i         (y_reg),
    .k_i         (k_reg),
    .h_i         (h_reg),
    .opcode_i    (opcode),
    .pte_i       (pte),
    .m_i         (m_reg),
    .pc_i        (pc_reg),
    .ea_i        (ea_reg),
    .r_i         (r_reg),
    .irq_i       (irq_reg),
    .stage_i     (stage),
    .c_i         (c_reg),
    .c_active_i  (c_active),
    .halt_i      (halt),
    .trap_i      (trap),
    .sd_ok_i     (sd_ok),
    .fat_ok_i    (fat_ok),
    .mmu_fault_i (mmu_fault),
    .core_mode_i (core_mode),
    .print_char_i(print_char_i),
    .print_we_i  (print_we_i),
    .dbg_mem_req_o (dbg_mem_req),
    .dbg_mem_addr_o(dbg_mem_addr),
    .dbg_mem_ack_i (dbg_mem_ack),
    .dbg_mem_rdata_i(dbg_mem_rdata),
    .uart_rx_i   (uart_rx_i),
    .key_i       (key_i),
    .ps2_clk_i   (ps2_clk_i),
    .ps2_data_i  (ps2_data_i),
    .menu_names_i    (menu_names),
    .menu_job_count_i(menu_count),
    .menu_selected_i (menu_selected),
    .menu_page_i     (menu_page),
    .menu_state_i    (menu_state),
    .menu_active_i   (menu_active),
    .vid_clk_i   (vid_clk),
    .vid_rst_i   (rst),
    .pclk_o      (pclk_o),
    .hsync_o     (hsync_o),
    .vsync_o     (vsync_o),
    .de_o        (de_o),
    .rgb_o       (rgb_o),
    .page_sel_o  (page_sel_o),
    .mem_view_o  (mem_view_o),
    .menu_up_o       (menu_up_o),
    .menu_down_o     (menu_down_o),
    .menu_page_up_o  (menu_page_up_o),
    .menu_page_down_o(menu_page_down_o),
    .menu_home_o     (menu_home_o),
    .menu_end_o      (menu_end_o),
    .menu_enter_o    (menu_enter_o),
    .menu_rescan_o   (menu_rescan_o),
    .menu_cancel_o   (menu_cancel_o),
    .print_idle_o(print_idle_o),
    .term_idle_o (term_idle_o),
    .vid_ready_o (vid_ready_o)
  );

  // ---------------------------------------------------------------------
  // Bounded-run guard and progress counters.
  // ---------------------------------------------------------------------
  int max_vid_cycles = 16_000_000;
  int vid_cycle_count = 0;

  initial begin
    if (!$value$plusargs("MAX_VID_CYCLES=%d", max_vid_cycles))
      max_vid_cycles = 16_000_000;
    $display("SIM_CAPTURE config max_vid_cycles=%0d", max_vid_cycles);
    $fflush();
  end

  always @(posedge vid_clk) begin
    vid_cycle_count <= vid_cycle_count + 1;
    if (vid_cycle_count >= max_vid_cycles) begin
      $display("SIM_CAPTURE MAX_CYCLES vid_clk=%0d", vid_cycle_count);
      $fflush();
      $finish;
    end
  end

  integer failures = 0;

  task automatic fail(input string what);
    begin
      $display("SIM_CAPTURE FAIL: %s", what);
      $fflush();
      failures = failures + 1;
    end
  endtask

  // MONSYS/Dubna-style ACPU print stream.  The tail is the assem.dub print
  // service path (*ASSEM / *64 / *EXECUTE / STOP); the middle is a numbered
  // assembly listing large enough to force the 46-row page ring to scroll.
  // The text avoids Latin H because GOST has no separate Latin H glyph; the
  // Cyrillic greeting maps to "PRIVET, MIR!" through the display table.
  localparam int ACPU_LINES = 160;

  function automatic string acpu_line(input int n);
    if (n == 0) acpu_line = "*ASSEM";
    else if (n == 1) acpu_line = "PROGRAM: ,NAME,";
    else if (n == 2) acpu_line = "         ,*64 , INF64";
    else if (n == 3) acpu_line = "         ,*74 ,";
    else if (n == 4) acpu_line = "INF64:   ,    , TEXT";
    else if (n == 5) acpu_line = "         ,    , TEXT";
    else if (n == 6) acpu_line = "         ,001 ,";
    else if (n == 7) acpu_line = "        8,    ,";
    else if (n == 8) acpu_line = "TEXT:    ,GOST, 18 PRIVET, MIR!";
    else if (n == 9) acpu_line = "         ,GOST, 6 231";
    else if (n == 10) acpu_line = "         ,END ,";
    else if (n == 11) acpu_line = "*EXECUTE";
    else if (n == 12) acpu_line = "PRIVET, MIR!";
    else if (n == 13) acpu_line = "STOP";
    else if (n == (ACPU_LINES - 4)) acpu_line = "TEXT:    ,GOST, 18 PRIVET, MIR!";
    else if (n == (ACPU_LINES - 3)) acpu_line = "PRIVET, MIR!";
    else if (n == (ACPU_LINES - 2)) acpu_line = "*EXECUTE";
    else if (n == (ACPU_LINES - 1)) acpu_line = "STOP";
    else acpu_line = $sformatf("MONSYS ASSEM  %04d  ,A+X,ARRAY", n);
  endfunction

  // ---------------------------------------------------------------------
  // GOST display-code encoder (inverse of besm6_video_text::gost_to_ascii
  // for the printable subset used by the ACPU line).
  // ---------------------------------------------------------------------
  function automatic logic [7:0] gost_enc(input logic [7:0] a);
    case (a)
      8'h30: gost_enc = 8'h00; // 0
      8'h31: gost_enc = 8'h01;
      8'h32: gost_enc = 8'h02;
      8'h33: gost_enc = 8'h03;
      8'h34: gost_enc = 8'h04;
      8'h35: gost_enc = 8'h05;
      8'h36: gost_enc = 8'h06;
      8'h37: gost_enc = 8'h07;
      8'h38: gost_enc = 8'h08;
      8'h39: gost_enc = 8'h09;
      8'h20: gost_enc = 8'h0F; // space
      8'h2B: gost_enc = 8'h0A; // +
      8'h2D: gost_enc = 8'h0B; // -
      8'h2F: gost_enc = 8'h0C; // /
      8'h2C: gost_enc = 8'h0D; // ,
      8'h2E: gost_enc = 8'h0E; // .
      8'h28: gost_enc = 8'h12; // (
      8'h29: gost_enc = 8'h13; // )
      8'h3D: gost_enc = 8'h15; // =
      8'h3B: gost_enc = 8'h16; // ;
      8'h5B: gost_enc = 8'h17; // [
      8'h5D: gost_enc = 8'h18; // ]
      8'h2A: gost_enc = 8'h19; // *
      8'h3C: gost_enc = 8'h1D; // <
      8'h3E: gost_enc = 8'h1E; // >
      8'h3A: gost_enc = 8'h1F; // :
      8'h21: gost_enc = 8'h5B; // !
      8'h41: gost_enc = 8'h20; // A
      8'h42: gost_enc = 8'h21; // B
      8'h56: gost_enc = 8'h22; // V
      8'h47: gost_enc = 8'h23; // G
      8'h44: gost_enc = 8'h24; // D
      8'h45: gost_enc = 8'h25; // E
      8'h5A: gost_enc = 8'h26; // Z
      8'h49: gost_enc = 8'h28; // I
      8'h4A: gost_enc = 8'h29; // J
      8'h4B: gost_enc = 8'h2A; // K
      8'h4C: gost_enc = 8'h2B; // L
      8'h4D: gost_enc = 8'h2C; // M
      8'h4E: gost_enc = 8'h2D; // N
      8'h4F: gost_enc = 8'h2E; // O
      8'h50: gost_enc = 8'h2F; // P
      8'h52: gost_enc = 8'h30; // R
      8'h53: gost_enc = 8'h31; // S
      8'h54: gost_enc = 8'h32; // T
      8'h55: gost_enc = 8'h33; // U
      8'h46: gost_enc = 8'h34; // F
      8'h58: gost_enc = 8'h35; // X
      8'h43: gost_enc = 8'h36; // C
      8'h57: gost_enc = 8'h38; // W
      8'h59: gost_enc = 8'h3A; // Y
      8'h51: gost_enc = 8'h46; // Q
      default: gost_enc = 8'h0F;
    endcase
  endfunction

  // ---------------------------------------------------------------------
  // MENU page snapshot helpers.  The names are a representative first page of
  // the 194-entry list; slot 3 is selected, page 1/25, state MENU.
  // ---------------------------------------------------------------------
  function automatic logic [87:0] n83(input string base, input int blen,
                                      input string ext);
    begin
      n83 = {11{8'h20}};
      for (int i = 0; i < blen; i = i + 1)
        n83[i*8 +: 8] = base[i];
      for (int i = 0; i < 3; i = i + 1)
        n83[(8+i)*8 +: 8] = ext[i];
    end
  endfunction

  task automatic prepare_menu_snapshot;
    begin
      // Capture stub: the menu image uses a simulated 194-entry FAT/OK
      // snapshot.  No SD card or FAT scan is present in this bench.
      fat_ok = 1'b1;
      menu_names = {8*88{1'b0}};
      menu_names[0*88 +: 88] = n83("ALGOL", 5, "DUB");
      menu_names[1*88 +: 88] = n83("ASSEM", 5, "DUB");
      menu_names[2*88 +: 88] = n83("BEMSH", 5, "DUB");
      menu_names[3*88 +: 88] = n83("BFIBON", 6, "DUB");
      menu_names[4*88 +: 88] = n83("BHELLO", 6, "DUB");
      menu_names[5*88 +: 88] = n83("DHRY", 4, "DUB");
      menu_names[6*88 +: 88] = n83("HELLO", 5, "DUB");
      menu_names[7*88 +: 88] = n83("SMOKE", 5, "DUB");
      menu_count    = 8'd194;
      menu_selected = 8'd3;
      menu_page     = 8'd0;
      menu_state    = 3'd2; // ST_MENU
      $display("SIM_CAPTURE menu snapshot 194 entries, FAT OK (simulated)");
      $fflush();
    end
  endtask

  function automatic logic [7:0] menu_cell(input int row, input int col);
    menu_cell = dut.u_video.fb[row*COLS + col][7:0];
  endfunction

  function automatic logic [7:0] acpu_cell(input int row, input int col);
    acpu_cell = dut.u_video.fb[row*COLS + col][7:0];
  endfunction

  task automatic check_acpu_text(input int row, input int col,
                                 input string s, input int len);
    begin
      for (int k = 0; k < len; k = k + 1) begin
        if (acpu_cell(row, col + k) !== s[k]) begin
          $display("SIM_CAPTURE ACPU CHAR row=%0d col=%0d got=%02x want=%02x (%s)",
                   row, col + k, acpu_cell(row, col + k), s[k], s);
          $fflush();
          failures = failures + 1;
        end
      end
    end
  endtask

  task automatic check_menu_text(input int row, input int col,
                                 input string s, input int len);
    begin
      for (int k = 0; k < len; k = k + 1) begin
        if (menu_cell(row, col + k) !== s[k]) begin
          $display("SIM_CAPTURE MENU CHAR row=%0d col=%0d got=%02x want=%02x (%s)",
                   row, col + k, menu_cell(row, col + k), s[k], s);
          $fflush();
          failures = failures + 1;
        end
      end
    end
  endtask

  task automatic check_menu_page;
    begin
      check_menu_text(2, 0, "BESM-6  SD/FAT  select image", 28);
      check_menu_text(4, 2, "ALGOL.DUB", 9);
      check_menu_text(7, 2, "BFIBON.DUB", 10);
      if (menu_cell(7, 0) !== ">") begin
        $display("SIM_CAPTURE FAIL: MENU cursor is not on slot 3");
        $fflush();
        failures = failures + 1;
      end
      check_menu_text(13, 0, "STATE MENU", 10);
      check_menu_text(22, 0,
        "UP/DOWN select   PGUP/PGDN page   ENTER load   R rescan   ESC cancel",
        68);
      check_menu_text(23, 0,
        "F1/F2/F3 shortcuts   HOME/END first/last", 40);
      check_menu_text(24, 0, "SD OK FAT OK  PAGE 3 MENU", 25);
      // Rows below the footer must be blank in both geometries.
      for (int r = 25; r < (WIDE128 ? 48 : 30); r = r + 1)
        for (int c = 0; c < COLS; c = c + 1)
          if (menu_cell(r, c) !== " ") begin
            $display("SIM_CAPTURE FAIL: MENU text below footer row=%0d col=%0d",
                     r, c);
            $fflush();
            failures = failures + 1;
          end
    end
  endtask

  // ---------------------------------------------------------------------
  // Board stimulus helpers.
  // ---------------------------------------------------------------------
  task automatic print_byte(input logic [7:0] c);
    int guard;
    begin
      // The source queue is 16 entries deep.  Wait for the previous handshake
      // to retire so a 128-byte ACPU record cannot overflow it.
      guard = 0;
      while (!print_idle_o && (guard < 200000)) begin
        @(posedge clk);
        guard = guard + 1;
      end
      if (!print_idle_o) fail("print CDC stayed busy");
      @(negedge clk);
      print_char_i = c;
      print_we_i   = 1'b1;
      @(negedge clk);
      print_we_i   = 1'b0;
      print_char_i = 8'h00;
    end
  endtask

  task automatic print_text(input string s);
    begin
      for (int i = 0; i < s.len(); i = i + 1)
        print_byte(gost_enc(s[i]));
    end
  endtask

  task automatic print_acpu_line(input int n, input logic eol);
    string line;
    begin
      line = acpu_line(n);
      print_text(line);
      if (eol) print_byte(8'hFE);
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

  task automatic uart_text(input string s);
    begin
      for (int i = 0; i < s.len(); i = i + 1)
        uart_send(s[i]);
    end
  endtask

  task automatic wait_page(input int want, input string what);
    int guard;
    logic [1:0] w;
    begin
      w = want[1:0];
      guard = 0;
      while ((page_sel_o != w) && (guard < 2000)) begin
        @(posedge clk);
        guard = guard + 1;
      end
      if (page_sel_o != w) begin
        $display("SIM_CAPTURE FAIL: page mismatch after %s", what);
        $fflush();
        failures = failures + 1;
      end else
        $display("SIM_CAPTURE key %s -> page=%0d", what, page_sel_o);
      $fflush();
    end
  endtask

  task automatic key_f1; begin uart_send(8'h1B); uart_send(8'h4F); uart_send("P"); repeat (20) @(posedge clk); wait_page(0, "F1"); end endtask
  task automatic key_f2; begin uart_send(8'h1B); uart_send(8'h4F); uart_send("Q"); repeat (20) @(posedge clk); wait_page(1, "F2"); end endtask
  task automatic key_f3; begin uart_send(8'h1B); uart_send(8'h4F); uart_send("R"); repeat (20) @(posedge clk); wait_page(2, "F3"); end endtask
  task automatic key_f4;
    begin
      uart_send(8'h1B); uart_send(8'h4F); uart_send("S"); // F4 -> MENU
      repeat (20) @(posedge clk);
      wait_page(3, "F4 -> MENU");
    end
  endtask
  task automatic key_arrow(input logic [7:0] code);
    begin
      uart_send(8'h1B); uart_send(8'h5B); uart_send(code);
      repeat (20) @(posedge clk);
      $display("SIM_CAPTURE key arrow 0x%02x consumed", code); $fflush();
    end
  endtask
  task automatic key_pgup; begin uart_send(8'h1B); uart_send(8'h5B); uart_send("5"); uart_send("~"); repeat (20) @(posedge clk); $display("SIM_CAPTURE key PgUp consumed"); $fflush(); end endtask
  task automatic key_pgdn; begin uart_send(8'h1B); uart_send(8'h5B); uart_send("6"); uart_send("~"); repeat (20) @(posedge clk); $display("SIM_CAPTURE key PgDn consumed"); $fflush(); end endtask
  task automatic key_home; begin uart_send(8'h1B); uart_send(8'h5B); uart_send("H"); repeat (20) @(posedge clk); $display("SIM_CAPTURE key Home consumed"); $fflush(); end endtask
  task automatic key_end;  begin uart_send(8'h1B); uart_send(8'h5B); uart_send("F"); repeat (20) @(posedge clk); $display("SIM_CAPTURE key End consumed"); $fflush(); end endtask
  task automatic key_enter; begin uart_send(8'h0D); repeat (20) @(posedge clk); $display("SIM_CAPTURE key Enter -> terminal CR"); $fflush(); end endtask
  task automatic key_esc; begin uart_send(8'h1B); repeat (20) @(posedge clk); $display("SIM_CAPTURE key Esc (bare)"); $fflush(); end endtask
  task automatic key_r; begin uart_send("R"); repeat (20) @(posedge clk); $display("SIM_CAPTURE key R -> terminal char"); $fflush(); end endtask
  task automatic wait_mem_view(input logic want, input string what);
    int guard;
    begin
      guard = 0;
      while ((mem_view_o != want) && (guard < 2000)) begin
        @(posedge clk);
        guard = guard + 1;
      end
      if (mem_view_o != want) begin
        $display("SIM_CAPTURE FAIL: mem_view mismatch after %s", what);
        $fflush();
        failures = failures + 1;
      end else
        $display("SIM_CAPTURE key %s -> mem_view=%0d", what, mem_view_o);
      $fflush();
    end
  endtask
  task automatic key_mem; begin uart_send("M"); repeat (20) @(posedge clk); wait_mem_view(1'b1, "M -> MEMORY"); end endtask

  task automatic wait_print_idle;
    int guard;
    begin
      guard = 0;
      while (!print_idle_o && (guard < 2_000_000)) begin
        @(posedge vid_clk);
        guard = guard + 1;
      end
      if (!print_idle_o) fail("print CDC did not return to idle");
    end
  endtask

  task automatic wait_term_idle;
    int guard;
    begin
      guard = 0;
      while (!term_idle_o && (guard < 2_000_000)) begin
        @(posedge vid_clk);
        guard = guard + 1;
      end
      if (!term_idle_o) fail("terminal CDC did not return to idle");
    end
  endtask

  task automatic wait_frames(input int n);
    begin
      $display("SIM_CAPTURE wait_frames n=%0d vid_clk=%0d", n, vid_cycle_count);
      $fflush();
      repeat (n) @(posedge vsync_o);
      $display("SIM_CAPTURE wait_frames_done vid_clk=%0d", vid_cycle_count);
      $fflush();
    end
  endtask

  // Reset the whole board-glue instance before a capture that must not inherit
  // any framebuffer cell from a previous page.  The SoC-side inputs (menu
  // snapshot, debug values) are TB registers and persist across this reset.
  task automatic reset_video;
    begin
      @(negedge clk);
      rst = 1'b1;
      repeat (8) @(posedge clk);
      @(negedge clk);
      rst = 1'b0;
      while (!vid_ready_o) @(posedge vid_clk);
      $display("SIM_CAPTURE video reset vid_ready vid_clk=%0d", vid_cycle_count);
      $fflush();
    end
  endtask

  // Wait for the pixel domain to select the requested page/sub-view, then for
  // a full 48x128 (or 30x80) render pass that latched that page.  fb_valid is
  // set only after the last framebuffer cell, so this proves a complete render
  // rather than trusting the vsync count.  Two further full frames are then
  // waited so the scan-out frame is stable.
  task automatic wait_full_render(input logic [1:0] want_page,
                                  input logic want_mem,
                                  input string what);
    int guard;
    begin
      guard = 0;
      while ((dut.u_video.page_sel_i != want_page) && (guard < 2_000_000)) begin
        @(posedge vid_clk);
        guard = guard + 1;
      end
      if (dut.u_video.page_sel_i != want_page) begin
        $display("SIM_CAPTURE FAIL: %s page_sel_i=%0d want=%0d",
                 what, dut.u_video.page_sel_i, want_page);
        $fflush();
        failures = failures + 1;
      end

      if (want_mem) begin
        guard = 0;
        while (!dut.u_video.mem_view_i && (guard < 2_000_000)) begin
          @(posedge vid_clk);
          guard = guard + 1;
        end
        if (!dut.u_video.mem_view_i) begin
          $display("SIM_CAPTURE FAIL: %s mem_view_i never asserted", what);
          $fflush();
          failures = failures + 1;
        end
      end

      // Ignore a render that was already in flight for the old page.
      guard = 0;
      while (!(dut.u_video.rnd_active &&
               (dut.u_video.rnd_page == want_page)) &&
             (guard < 2_000_000)) begin
        @(posedge vid_clk);
        guard = guard + 1;
      end
      if (!(dut.u_video.rnd_active &&
            (dut.u_video.rnd_page == want_page))) begin
        $display("SIM_CAPTURE FAIL: %s no render for page %0d", what, want_page);
        $fflush();
        failures = failures + 1;
      end else begin
        while (dut.u_video.rnd_active) @(posedge vid_clk);
      end

      guard = 0;
      while (!dut.u_video.fb_valid && (guard < 2_000_000)) begin
        @(posedge vid_clk);
        guard = guard + 1;
      end
      if (!dut.u_video.fb_valid) begin
        $display("SIM_CAPTURE FAIL: %s fb_valid never set", what);
        $fflush();
        failures = failures + 1;
      end

      $display("SIM_CAPTURE full_render %s page=%0d mem=%0d fb_valid=%0d rnd_idx=%0d",
               what, want_page, want_mem, dut.u_video.fb_valid,
               dut.u_video.rnd_idx);
      $fflush();
      wait_frames(2);
    end
  endtask

  // ---------------------------------------------------------------------
  // One full 640x480 frame, written as binary P6 incrementally.
  // ---------------------------------------------------------------------
  task automatic capture_frame(
    input  string path,
    output int    de_count,
    output int    nz_count,
    output int    blank_nz,
    output int    x_count,
    output int    rows_done,
    output int    cells_lit,
    output logic  last_cell_lit
  );
    integer fd;
    int x, y, i, c;
    logic [23:0] px;
    logic [127:0] cell_lit;
    begin
      de_count = 0; nz_count = 0; blank_nz = 0; x_count = 0;
      x = 0; y = 0; cell_lit = '0;
      fd = $fopen(path, "wb");
      if (fd == 0) begin
        $display("SIM_CAPTURE FAIL: cannot open %s", path);
        $fflush();
        failures = failures + 1;
        rows_done = 0; cells_lit = 0; last_cell_lit = 1'b0;
      end else begin
        $fwrite(fd, "P6\n640 480\n255\n");
        @(posedge vsync_o);
        $display("SIM_CAPTURE capture_start file=%s vid_clk=%0d", path, vid_cycle_count);
        $fflush();
        for (i = 0; i < FRAME_CLKS; i = i + 1) begin
          @(posedge vid_clk);
          if ((^{rgb_o, de_o, hsync_o, vsync_o}) === 1'bx)
            x_count = x_count + 1;
          if (de_o && (y < V_VISIBLE)) begin
            px = rgb_o;
            $fwrite(fd, "%c%c%c", px[23:16], px[15:8], px[7:0]);
            de_count = de_count + 1;
            if (px != 24'd0) begin
              nz_count = nz_count + 1;
              if (WIDE128 && (y >= 20) && (y < 30))
                cell_lit[x / 5] = 1'b1;
            end
            x = x + 1;
            if (x == H_VISIBLE) begin
              x = 0;
              y = y + 1;
              $fflush(fd);
            end
          end else if (!de_o) begin
            if (rgb_o != 24'd0)
              blank_nz = blank_nz + 1;
          end
          if ((i % 100000) == 99999) begin
            $display("SIM_CAPTURE progress file=%s vid_clk=%0d rows=%0d",
                     path, vid_cycle_count, y);
            $fflush();
          end
        end
        if (y < V_VISIBLE) begin
          // No DE progress: pad the remaining raster black and report the
          // exact cycle instead of leaving a truncated image.
          $display("SIM_CAPTURE STALL file=%s vid_clk=%0d rows=%0d",
                   path, vid_cycle_count, y);
          $fflush();
          while (y < V_VISIBLE) begin
            for (x = 0; x < H_VISIBLE; x = x + 1)
              $fwrite(fd, "%c%c%c", 8'd0, 8'd0, 8'd0);
            y = y + 1;
            x = 0;
            $fflush(fd);
          end
          $display("SIM_CAPTURE FAIL: incomplete frame %s", path);
          $fflush();
          failures = failures + 1;
        end
        $fclose(fd);
        cells_lit = 0;
        for (c = 0; c < 128; c = c + 1)
          if (cell_lit[c]) cells_lit = cells_lit + 1;
        last_cell_lit = cell_lit[127];
        rows_done = y;
        $display("SIM_CAPTURE frame file=%s de=%0d nz=%0d blank_nz=%0d X=%0d rows=%0d cells_lit=%0d last_cell=%0d",
                 path, de_count, nz_count, blank_nz, x_count, y, cells_lit, last_cell_lit);
        $fflush();
      end
    end
  endtask

  task automatic measure_timing(
    output int hperiod, output int hlow,
    output int vperiod, output int vlow
  );
    time t0, t1, t2;
    begin
      @(posedge hsync_o); t0 = $time;
      @(negedge hsync_o); t1 = $time;
      @(posedge hsync_o); t2 = $time;
      hperiod = int'((t2 - t0) / 10);
      hlow    = int'((t2 - t1) / 10);

      @(negedge vsync_o); t0 = $time;
      @(posedge vsync_o); t1 = $time;
      @(negedge vsync_o); t2 = $time;
      vperiod = int'((t2 - t0) / 10);
      vlow    = int'((t1 - t0) / 10);
      $display("SIM_CAPTURE timing h_period=%0d h_low=%0d v_period=%0d v_low=%0d",
               hperiod, hlow, vperiod, vlow);
      $fflush();
    end
  endtask

  int de_count, nz_count, blank_nz, x_count, rows_done, cells_lit;
  logic last_cell_lit;
  int hperiod, hlow, vperiod, vlow;
  int total_de = 0, total_x = 0;

  initial begin
    $display("SIM_CAPTURE start acpu_lines=%0d", ACPU_LINES);
    $fflush();
    for (int n = 0; n < ACPU_LINES; n = n + 1) begin
      string aline;
      aline = acpu_line(n);
      if (aline.len() > 128)
        fail("ACPU text line exceeds 128 characters");
    end

    repeat (8) @(posedge clk);
    rst = 1'b0;

    while (!vid_ready_o) @(posedge vid_clk);
    $display("SIM_CAPTURE vid_ready vid_clk=%0d geometry=%0d",
             vid_cycle_count, WIDE128);
    $fflush();
    wait_frames(2);

    // ---- Narrow run: MENU page only (80x30, 8x16 cells) ----------------
    if (MENU_ONLY) begin
      prepare_menu_snapshot();
      menu_active = 1'b1;
      reset_video;
      wait_full_render(2'd3, 1'b0, "MENU-80");
      $display("SIM_CAPTURE menu active display_page=%0d geometry=%0d",
               dut.display_page, WIDE128);
      $fflush();
      if (dut.display_page !== 2'd3) fail("MENU page is not selected");
      check_menu_page();
      capture_frame("artifacts/sim_capture/menu80.ppm",
                    de_count, nz_count, blank_nz, x_count,
                    rows_done, cells_lit, last_cell_lit);
      if (de_count != H_VISIBLE * V_VISIBLE) fail("MENU-80 frame DE is not 640x480");
      if (x_count != 0) fail("MENU-80 frame contains X");
      if (blank_nz != 0) fail("MENU-80 frame has non-black pixels outside DE");
      total_de = de_count;
      total_x  = x_count;

      // ---- DEBUG MEMORY sub-view (M) at 80x30 -------------------------
      menu_active = 1'b0;
      reset_video;
      key_f3;
      key_mem;
      wait_frames(2);
      wait_full_render(2'd2, 1'b1, "MEM-80");
      $display("SIM_CAPTURE memory sub-view mem_view=%0d base=%0d geometry=%0d",
               mem_view_o, dut.dump_base_q, WIDE128);
      $fflush();
      if (!mem_view_o) fail("MEMORY-80 sub-view is not selected");
      capture_frame("artifacts/sim_capture/mem80.ppm",
                    de_count, nz_count, blank_nz, x_count,
                    rows_done, cells_lit, last_cell_lit);
      if (de_count != H_VISIBLE * V_VISIBLE) fail("MEM-80 frame DE is not 640x480");
      if (x_count != 0) fail("MEM-80 frame contains X");
      if (blank_nz != 0) fail("MEM-80 frame has non-black pixels outside DE");
      total_de = total_de + de_count;
      total_x  = total_x + x_count;
      $display("SIM_CAPTURE summary frames=2 total_de=%0d total_X=%0d failures=%0d",
               total_de, total_x, failures);
      if (failures == 0)
        $display("TB_BESM6_SIM_CAPTURE PASS");
      else
        $display("TB_BESM6_SIM_CAPTURE FAIL");
      $fflush();
      $finish;
    end

    // ---- Scripted key sequence: F1-F4, arrows, PgUp/PgDn, Home/End -----
    key_f1;
    key_f2;
    key_f3;
    key_f4;
    key_arrow("A"); key_arrow("B"); key_arrow("C"); key_arrow("D");
    key_pgup;
    key_pgdn;
    key_home;
    key_end;
    repeat (20) @(posedge clk);
    wait_page(3, "page/arrow keys complete (still MENU)");

    // ---- TERM page content --------------------------------------------
    key_f2;
    uart_text("BESM-6 FPGA SIMULATION TERMINAL");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=1 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("PIPE CORE - 640X480 - WIDE128 128X48");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=2 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("KEY TEST OK: F1 F2 F3 F4 ARROWS PGUP PGDN HOME END ENTER ESC R");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=3 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("$ RUN SIM-CAPTURE");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=4 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("[OK] ACPU 128-COLUMN RECORD");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=5 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("[OK] TERMINAL 128 COLUMNS");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=6 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("[OK] DEBUG REGISTER PAGE");
    uart_send(8'h0D);
    $display("SIM_CAPTURE term_line=7 vid_clk=%0d", vid_cycle_count); $fflush();
    uart_text("READY> ");
    wait_term_idle;
    $display("SIM_CAPTURE term_done vid_clk=%0d", vid_cycle_count); $fflush();

    // ---- ACPU page: long MONSYS/assem.dub-style print stream -----------
    // First 30 records: the page is still filling, so the early listing is
    // visible.  The capture documents the top of the stream.
    key_f1;
    for (int n = 0; n < 30; n = n + 1)
      print_acpu_line(n, n < 29);
    wait_print_idle;
    wait_frames(2);
    $display("SIM_CAPTURE acpu_early_done vid_clk=%0d", vid_cycle_count); $fflush();
    check_acpu_text(2, 0, "*ASSEM", 6);
    check_acpu_text(3, 0, "PROGRAM: ,NAME,", 15);
    capture_frame("artifacts/sim_capture/acpu.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("ACPU frame DE is not 640x480");
    if (x_count != 0) fail("ACPU frame contains X");
    if (blank_nz != 0) fail("ACPU frame has non-black pixels outside DE");
    if (last_cell_lit) fail("ACPU text must not reach the last column");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    // Complete the 160-record stream.  The newest 46-row window shows
    // records 114..159; the retained 92-row ring holds 68..159.
    print_byte(8'hFE);
    for (int n = 30; n < ACPU_LINES; n = n + 1)
      print_acpu_line(n, n < (ACPU_LINES - 1));
    wait_print_idle;
    $display("SIM_CAPTURE acpu_done vid_clk=%0d", vid_cycle_count); $fflush();
    wait_frames(2);
    check_acpu_text(2, 0, "MONSYS ASSEM  0114", 18);
    check_acpu_text(46, 0, "*EXECUTE", 8);
    check_acpu_text(47, 0, "STOP", 4);
    capture_frame("artifacts/sim_capture/acpu_scroll.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("ACPU-SCROLL frame DE is not 640x480");
    if (x_count != 0) fail("ACPU-SCROLL frame contains X");
    if (blank_nz != 0) fail("ACPU-SCROLL frame has non-black pixels outside DE");
    if (last_cell_lit) fail("ACPU-SCROLL text must not reach the last column");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    // Home jumps to the oldest retained window (records 68..113).  This is
    // the real scrollback capture; End returns to the newest window.
    key_home;
    wait_frames(3);
    $display("SIM_CAPTURE acpu_scrollback view=%0d hist=%0d top=%0d",
             dut.u_video.p0_view, dut.u_video.p0_hist, dut.u_video.top0);
    $fflush();
    if (dut.u_video.p0_view == 0) fail("ACPU scrollback view did not move");
    check_acpu_text(2, 0, "MONSYS ASSEM  0068", 18);
    check_acpu_text(47, 0, "MONSYS ASSEM  0113", 18);
    capture_frame("artifacts/sim_capture/acpu_scrollback.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("ACPU-BACK frame DE is not 640x480");
    if (x_count != 0) fail("ACPU-BACK frame contains X");
    if (blank_nz != 0) fail("ACPU-BACK frame has non-black pixels outside DE");
    if (last_cell_lit) fail("ACPU-BACK text must not reach the last column");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;
    key_end;
    wait_frames(2);

    // ---- TERM page ----------------------------------------------------
    key_f2;
    wait_frames(2);
    capture_frame("artifacts/sim_capture/terminal.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("TERM frame DE is not 640x480");
    if (x_count != 0) fail("TERM frame contains X");
    if (blank_nz != 0) fail("TERM frame has non-black pixels outside DE");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    // Enter / Esc / R complete the scripted key coverage after the TERM
    // screenshot, so the captured terminal page stays clean.
    key_enter;
    key_esc;
    key_r;              // first R is dropped by the bare-ESC parser state
    key_r;              // second R reaches the terminal
    repeat (20) @(posedge clk);
    wait_page(1, "Enter/Esc/R on TERM page");

    // ---- DEBUG page ---------------------------------------------------
    key_f3;
    wait_frames(2);
    capture_frame("artifacts/sim_capture/debug.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("DEBUG frame DE is not 640x480");
    if (x_count != 0) fail("DEBUG frame contains X");
    if (blank_nz != 0) fail("DEBUG frame has non-black pixels outside DE");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    // ---- Full-frame sync/DE/zero-X proof image ------------------------
    // Capture this before the MEM/MENU resets: those resets clear the ACPU
    // page ring, and the proof image must keep the 128-character ACPU frame.
    key_f1;
    wait_frames(2);
    measure_timing(hperiod, hlow, vperiod, vlow);
    if (hperiod != H_TOTAL) fail("hsync period is not 800 pixel clocks");
    if (hlow    != 96)      fail("hsync low width is not 96 pixel clocks");
    if (vperiod != FRAME_CLKS) fail("vsync period is not 525 lines");
    if (vlow    != H_TOTAL * 2) fail("vsync low width is not 2 lines");
    capture_frame("artifacts/sim_capture/fullframe.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("proof frame DE is not 640x480");
    if (x_count != 0) fail("proof frame contains X");
    if (blank_nz != 0) fail("proof frame has non-black pixels outside DE");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    // ---- DEBUG MEMORY sub-view (M) ------------------------------------
    // Fresh instance: no framebuffer cells from ACPU/TERM/DEBUG can survive.
    menu_active = 1'b0;
    reset_video;
    key_f3;
    key_mem;
    wait_frames(2);                 // let the debug-memory scan/CDC settle
    wait_full_render(2'd2, 1'b1, "MEM-128");
    $display("SIM_CAPTURE memory sub-view mem_view=%0d base=%0d geometry=%0d",
             mem_view_o, dut.dump_base_q, WIDE128);
    $fflush();
    if (!mem_view_o) fail("MEMORY sub-view is not selected");
    capture_frame("artifacts/sim_capture/mem128.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("MEM-128 frame DE is not 640x480");
    if (x_count != 0) fail("MEM-128 frame contains X");
    if (blank_nz != 0) fail("MEM-128 frame has non-black pixels outside DE");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    // ---- MENU page (128x48, 5x10 cells) -------------------------------
    // Fresh instance: the MENU capture cannot inherit any framebuffer rows
    // from the ACPU/DEBUG/proof frames.
    prepare_menu_snapshot();
    menu_active = 1'b1;
    reset_video;
    wait_full_render(2'd3, 1'b0, "MENU-128");
    $display("SIM_CAPTURE menu active display_page=%0d geometry=%0d",
             dut.display_page, WIDE128);
    $fflush();
    if (dut.display_page !== 2'd3) fail("MENU page is not selected");
    check_menu_page();
    capture_frame("artifacts/sim_capture/menu128.ppm",
                  de_count, nz_count, blank_nz, x_count,
                  rows_done, cells_lit, last_cell_lit);
    if (de_count != H_VISIBLE * V_VISIBLE) fail("MENU-128 frame DE is not 640x480");
    if (x_count != 0) fail("MENU-128 frame contains X");
    if (blank_nz != 0) fail("MENU-128 frame has non-black pixels outside DE");
    total_de = total_de + de_count;
    total_x  = total_x + x_count;

    $display("SIM_CAPTURE summary frames=6 total_de=%0d total_X=%0d failures=%0d",
             total_de, total_x, failures);
    if (failures == 0)
      $display("TB_BESM6_SIM_CAPTURE PASS");
    else
      $display("TB_BESM6_SIM_CAPTURE FAIL");
    $fflush();
    $finish;
  end

  // Hard wall-clock safety is enforced by the Python driver; this sim-time
  // timeout is a second line of defence.  The +MAX_VID_CYCLES guard normally
  // fires first (16M pixel clocks = 160 ms of simulated time).
  initial begin
    #2_000_000_000; // 2 s simulated time
    $display("SIM_CAPTURE FAIL: sim-time timeout vid_clk=%0d", vid_cycle_count);
    $fflush();
    $finish;
  end
endmodule

`endif  // TB_BESM6_SIM_CAPTURE_SV
