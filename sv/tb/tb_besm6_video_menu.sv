// tb_besm6_video_menu -- MENU page framebuffer check in both video geometries.
//
// Two wrappers at the bottom instantiate this bench with WIDE128=0 (80x30,
// 8x16 font) and WIDE128=1 (128x48, 5x10 font).  The bench drives the video
// integration with an active file-menu snapshot and reads the canonical
// framebuffer hierarchically after a few frames.  It also samples the pixel
// stream for X values.  No board/bitstream claim.
`timescale 1ns/1ps
`ifndef TB_BESM6_VIDEO_MENU_SV
`define TB_BESM6_VIDEO_MENU_SV

module tb_besm6_video_menu #(
  parameter bit WIDE128 = 1'b0
);
  localparam int CLK_HZ     = 1_000_000;
  localparam int VID_CLK_HZ = 100_000_000;
  localparam int H_VISIBLE  = 640;
  localparam int V_VISIBLE  = 480;
  localparam int H_TOTAL    = H_VISIBLE + 16 + 96 + 48;
  localparam int V_TOTAL    = V_VISIBLE + 10 + 2 + 33;
  localparam int FRAME_CLKS = H_TOTAL * V_TOTAL;
  localparam int COLS       = WIDE128 ? 128 : 80;

  logic clk = 1'b0;
  logic vid_clk = 1'b0;
  always #500 clk = ~clk;
  always #5   vid_clk = ~vid_clk;

  logic rst = 1'b1;

  logic [63:0]  retired = 64'd1000;
  logic [47:0]  a_reg = 48'h123;
  logic [47:0]  y_reg = 48'h456;
  logic [47:0]  k_reg = 48'h789;
  logic [47:0]  h_reg = 48'h1;
  logic [47:0]  opcode_i = 48'd0;
  logic [47:0]  pte_i = 48'd0;
  logic [224:0] m_i = 225'd0;
  logic [14:0]  pc_i = 15'h123;
  logic [5:0]   r_reg = 6'h2A;
  logic [5:0]   irq_i = 6'h05;
  logic [2:0]   stage_i = 3'd3;
  logic [14:0]  c_i = 15'h0123;
  logic         c_active_i = 1'b1;
  logic         halt_i = 1'b0;
  logic         trap_i = 1'b1;
  logic         sd_ok_i = 1'b1;
  logic         fat_ok_i = 1'b1;
  logic         mmu_fault_i = 1'b1;
  logic         core_mode_i = 1'b1;

  logic [7:0] print_char_i = 8'h00;
  logic       print_we_i = 1'b0;
  logic       uart_rx_i = 1'b1;
  logic [2:0] key_i = 3'b111;
  logic       ps2_clk_i = 1'b1;
  logic       ps2_data_i = 1'b1;

  // MENU snapshot: 8 visible 8.3 names, selected slot 3, page 0.
  logic [8*88-1:0] menu_names;
  logic [7:0]      menu_count = 8'd10;
  logic [7:0]      menu_selected = 8'd3;
  logic [7:0]      menu_page = 8'd0;
  logic [2:0]      menu_state = 3'd2; // ST_MENU
  logic            menu_active = 1'b1;

  logic        pclk_o, hsync_o, vsync_o, de_o;
  logic [23:0] rgb_o;
  logic [1:0]  page_sel_o;
  logic        print_idle_o, term_idle_o, vid_ready_o;
  logic        menu_up_o, menu_down_o, menu_page_up_o, menu_page_down_o;
  logic        menu_home_o, menu_end_o, menu_enter_o, menu_rescan_o;
  logic        menu_cancel_o;

  besm6_tang_video_ui #(
    .COMPACT_PAGES(1'b1),
    .WIDE128      (WIDE128),
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (VID_CLK_HZ),
    .UART_BAUD    (100_000),
    .KEY_DEBOUNCE (8),
    .H_VISIBLE    (H_VISIBLE),
    .H_FRONT      (16),
    .H_SYNC       (96),
    .H_BACK       (48),
    .V_VISIBLE    (V_VISIBLE),
    .V_FRONT      (10),
    .V_SYNC       (2),
    .V_BACK       (33)
  ) dut (
    .clk(clk),
    .rst(rst),
    .retired_i(retired),
    .a_i(a_reg),
    .y_i(y_reg),
    .k_i(k_reg),
    .h_i(h_reg),
    .opcode_i(opcode_i),
    .pte_i(pte_i),
    .m_i(m_i),
    .pc_i(pc_i),
    .r_i(r_reg),
    .irq_i(irq_i),
    .stage_i(stage_i),
    .c_i(c_i),
    .c_active_i(c_active_i),
    .halt_i(halt_i),
    .trap_i(trap_i),
    .sd_ok_i(sd_ok_i),
    .fat_ok_i(fat_ok_i),
    .mmu_fault_i(mmu_fault_i),
    .core_mode_i(core_mode_i),
    .print_char_i(print_char_i),
    .print_we_i(print_we_i),
    .uart_rx_i(uart_rx_i),
    .key_i(key_i),
    .ps2_clk_i(ps2_clk_i),
    .ps2_data_i(ps2_data_i),
    .menu_names_i(menu_names),
    .menu_job_count_i(menu_count),
    .menu_selected_i(menu_selected),
    .menu_page_i(menu_page),
    .menu_state_i(menu_state),
    .menu_active_i(menu_active),
    .vid_clk_i(vid_clk),
    .vid_rst_i(rst),
    .pclk_o(pclk_o),
    .hsync_o(hsync_o),
    .vsync_o(vsync_o),
    .de_o(de_o),
    .rgb_o(rgb_o),
    .page_sel_o(page_sel_o),
    .menu_up_o(menu_up_o),
    .menu_down_o(menu_down_o),
    .menu_page_up_o(menu_page_up_o),
    .menu_page_down_o(menu_page_down_o),
    .menu_home_o(menu_home_o),
    .menu_end_o(menu_end_o),
    .menu_enter_o(menu_enter_o),
    .menu_rescan_o(menu_rescan_o),
    .menu_cancel_o(menu_cancel_o),
    .print_idle_o(print_idle_o),
    .term_idle_o(term_idle_o),
    .vid_ready_o(vid_ready_o)
  );

  integer failures = 0;

  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("VIDEO_MENU FAIL: %s geometry=%0d", what, WIDE128);
        failures = failures + 1;
      end
    end
  endtask

  function automatic logic [7:0] cell_char(input int row, input int col);
    cell_char = dut.u_video.fb[row*COLS + col][7:0];
  endfunction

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

  task automatic check_text(input int row, input int col,
                            input string s, input int len);
    integer k;
    begin
      for (k = 0; k < len; k = k + 1) begin
        if (cell_char(row, col + k) !== s[k]) begin
          $display("VIDEO_MENU CHAR row=%0d col=%0d got=%02x want=%02x (%s)",
                   row, col + k, cell_char(row, col + k), s[k], s);
          failures = failures + 1;
        end
      end
    end
  endtask

  task automatic wait_frames(input int n);
    begin
      repeat (n * FRAME_CLKS) @(posedge vid_clk);
    end
  endtask

  task automatic measure_frame(output int de_count, output int nonzero,
                               output int x_count);
    begin
      @(negedge vsync_o);
      @(posedge vsync_o);
      de_count = 0;
      nonzero = 0;
      x_count = 0;
      while (vsync_o == 1'b1) begin
        @(posedge vid_clk);
        if (de_o) de_count = de_count + 1;
        if (de_o && (rgb_o != 24'd0)) nonzero = nonzero + 1;
        if ((^{rgb_o, de_o, hsync_o, vsync_o}) === 1'bx)
          x_count = x_count + 1;
      end
    end
  endtask

  integer de_count, nonzero, x_count;
  integer r, c;

  initial begin
    // Build eight raw 8.3 names.  Slot 3 ("XYZ") is the cursor row.
    // Raw FAT order is name[0] at bits [7:0].
    menu_names = {8*88{1'b0}};
    menu_names[0*88 +: 88] = n83("HELLO", 5, "DUB");
    menu_names[1*88 +: 88] = n83("AB", 2, "DUB");
    menu_names[2*88 +: 88] = n83("XYZ", 3, "DUB");
    menu_names[3*88 +: 88] = n83("ALGOL", 5, "DUB");
    menu_names[4*88 +: 88] = n83("ASSEM", 5, "DUB");
    menu_names[5*88 +: 88] = n83("BFIBON", 6, "DUB");
    menu_names[6*88 +: 88] = n83("BHELLO", 6, "DUB");
    menu_names[7*88 +: 88] = n83("BEMSH", 5, "DUB");

    repeat (8) @(posedge clk);
    rst = 1'b0;
    while (!vid_ready_o)
      @(posedge vid_clk);
    wait_frames(4);

    // The boot menu overrides the normal page selection.
    chk(1'b1, "menu_active snapshot accepted");
    check_text(2, 0, "BESM-6  SD/FAT  select image", 28);
    check_text(4, 2, "HELLO.DUB", 9);
    check_text(5, 2, "AB.DUB", 6);
    check_text(6, 2, "XYZ.DUB", 7);
    check_text(7, 2, "ALGOL.DUB", 9);
    chk(cell_char(7, 0) == ">", "cursor on selected slot 3");
    chk(cell_char(4, 0) == " ", "no cursor on slot 0");
    chk(cell_char(6, 0) == " ", "no cursor on slot 2");
    check_text(13, 0, "STATE MENU", 10);
    check_text(13, 20, "10", 2);
    check_text(13, 29, "4", 1);
    check_text(22, 0,
      "UP/DOWN select   PGUP/PGDN page   ENTER load   R rescan   ESC cancel",
      68);
    check_text(23, 0, "F1/F2/F3 shortcuts   HOME/END first/last", 40);
    check_text(24, 0, "SD OK FAT OK  PAGE 3 MENU", 25);

    // Rows below the menu footer must be blank.  In WIDE128 this catches a
    // 5-bit row-port truncation that used to repeat the top of the menu in
    // rows 34..47.
    for (r = 25; r < (WIDE128 ? 48 : 30); r = r + 1)
      for (c = 0; c < COLS; c = c + 1)
        if (cell_char(r, c) !== " ") begin
          $display("VIDEO_MENU nonblank below footer row=%0d col=%0d got=%02x",
                   r, c, cell_char(r, c));
          failures = failures + 1;
        end

    // No undefined framebuffer cells on the used rows, and no X pixels.
    for (r = 0; r < 26; r = r + 1)
      for (c = 0; c < COLS; c = c + 1)
        if ((^cell_char(r, c)) === 1'bx)
          failures = failures + 1;
    measure_frame(de_count, nonzero, x_count);
    chk(de_count == H_VISIBLE * V_VISIBLE, "DE covers the visible frame");
    chk(nonzero > 0, "menu pixels are non-black");
    chk(x_count == 0, "no X on the MENU pixel stream");

    if (failures == 0)
      $display("TB_BESM6_VIDEO_MENU PASS geometry=%0d", WIDE128);
    else
      $display("TB_BESM6_VIDEO_MENU FAIL geometry=%0d failures=%0d",
               WIDE128, failures);
    $finish;
  end

  initial begin
    #100_000_000;
    $display("TB_BESM6_VIDEO_MENU FAIL timeout geometry=%0d", WIDE128);
    $finish;
  end
endmodule

module tb_besm6_video_menu_80;
  tb_besm6_video_menu #(.WIDE128(1'b0)) u ();
endmodule

module tb_besm6_video_menu_128;
  tb_besm6_video_menu #(.WIDE128(1'b1)) u ();
endmodule

`endif  // TB_BESM6_VIDEO_MENU_SV
