// besm6_tang_video_ui -- Tang board glue between the BESM-6 SoC and the
// platform-agnostic text video/UI core.
//
// This block is the only place where the SoC clock and the pixel clock meet.
// It owns:
//
//   * the two general Dock user keys and an optional third key, the PS/2
//     receiver and a parallel UART terminal receiver on the existing board
//     uart_rx_i;
//   * a single page-selection register fed by all three input paths;
//   * per-character CDC handshakes for the *64 print stream and terminal input;
//   * a rate-limited bundled-data CDC for the status/debug bundle.
//
// Clocking and reset:
//   clk / rst              SoC clock domain (33 or 25 MHz).
//   vid_clk_i / vid_rst_i  pixel domain (25.175 MHz nominal).
// The block generates a pixel-domain reset synchronizer from vid_rst_i and the
// SoC reset, so both sides of every CDC are reset together when the SoC is
// reset.  rst must already be synchronized to clk; the Tang top supplies its
// reset-synchronizer output.
//
// CDC policy:
//   * print and terminal characters cross in besm6_cdc_char_fifo: a
//     source-clock queue plus a two-phase bundled-data toggle handshake.  The
//     word bus is held stable from send to acknowledge; only the toggle bits
//     are synchronized.
//   * page selection, retired/cycles, flags and the 575-bit debug bundle cross
//     in one bundled-data toggle CDC (besm6_cdc_bundle) sent at most once per
//     4096 SoC clocks or on a page change.
//   * keyboard and UART receivers run entirely in the SoC domain.
//
// The PS/2 ASCII table below is a board-level convenience (US set 2, unshifted
// and shift for letters/digits/common punctuation).  It is not a complete
// keyboard layout engine; UART terminal input remains the full text path.
`ifndef BESM6_TANG_VIDEO_UI_SV
`define BESM6_TANG_VIDEO_UI_SV

module besm6_tang_video_ui #(
  parameter bit COMPACT_PAGES = 1'b0,
  // 1 = 128x48 grid of 5x10 cells (128-column АЦПУ page), 0 = 80x30 8x16.
  parameter bit WIDE128       = 1'b0,
  parameter int CLK_HZ        = 33_000_000,
  parameter int VID_CLK_HZ    = 25_175_000,
  parameter int UART_BAUD     = 115200,
  parameter int UART_DIV_W    = 16,
  parameter int KEY_DEBOUNCE  = 330_000,
  // Main-memory size for the debug-read window.  MEM_ADDR_W is the physical
  // word-address width of the selected board profile (15/16/17).
  parameter int MEM_WORDS     = 32768,
  parameter int MEM_ADDR_W    = 15,
  // Video timing passthrough.  Defaults are 640x480@60; a testbench may
  // shrink them, exactly like the standalone video testbenches.
  parameter int H_VISIBLE = 640,
  parameter int H_FRONT   = 16,
  parameter int H_SYNC    = 96,
  parameter int H_BACK    = 48,
  parameter int V_VISIBLE = 480,
  parameter int V_FRONT   = 10,
  parameter int V_SYNC    = 2,
  parameter int V_BACK    = 33
) (
  // ---------------------------------------------------------------------
  // SoC clock/reset and observability.
  // ---------------------------------------------------------------------
  input  logic        clk,
  input  logic        rst,

  input  logic [63:0]  retired_i,
  input  logic [47:0]  a_i,
  input  logic [47:0]  y_i,
  input  logic [47:0]  k_i,
  input  logic [47:0]  h_i,
  input  logic [47:0]  opcode_i,
  input  logic [47:0]  pte_i,
  input  logic [224:0] m_i,
  input  logic [14:0]  pc_i,
  input  logic [14:0]  ea_i = 15'd0,
  input  logic [5:0]   r_i,
  input  logic [5:0]   irq_i,
  input  logic [2:0]   stage_i,
  input  logic [14:0]  c_i,
  input  logic         c_active_i = 1'b0,
  input  logic         halt_i,
  input  logic         trap_i,
  input  logic         sd_ok_i,
  input  logic         fat_ok_i,
  input  logic         mmu_fault_i,
  input  logic         core_mode_i,

  // ---------------------------------------------------------------------
  // SoC print stream (GOST, from besm6_print) and board inputs.
  // ---------------------------------------------------------------------
  input  logic [7:0]   print_char_i,
  input  logic         print_we_i,

  // Idle-cycle main-memory debug port, SoC domain.  The board top wraps the
  // single CPU memory port with besm6_mem_debug_mux and connects this req/ack
  // pair.  The CPU port keeps priority; debug reads only use idle cycles.
  output logic         dbg_mem_req_o,
  output logic [16:0]  dbg_mem_addr_o,
  input  logic         dbg_mem_ack_i,
  input  logic [47:0]  dbg_mem_rdata_i,

  input  logic         uart_rx_i,
  input  logic [2:0]   key_i,
  input  logic         ps2_clk_i,
  input  logic         ps2_data_i,

  // ---------------------------------------------------------------------
  // Boot-file menu snapshot (SoC domain).  While menu_active_i is high the
  // video page is forced to MENU (page 3); after handover the normal page
  // selection is used again.  This is the only place the menu enters the
  // pixel domain, through the existing status bundle CDC.
  // ---------------------------------------------------------------------
  input  logic [8*88-1:0] menu_names_i,
  input  logic [7:0]   menu_job_count_i,
  input  logic [7:0]   menu_selected_i,
  input  logic [7:0]   menu_page_i,
  input  logic [2:0]   menu_state_i,
  input  logic         menu_active_i,

  // ---------------------------------------------------------------------
  // Pixel-clock domain and VGA pixel stream.
  // ---------------------------------------------------------------------
  input  logic         vid_clk_i,
  input  logic         vid_rst_i,
  output logic         pclk_o,
  output logic         hsync_o,
  output logic         vsync_o,
  output logic         de_o,
  output logic [23:0]  rgb_o,

  // Page selected by the keyboard front-end (SoC domain, for observability).
  output logic [1:0]   page_sel_o,
  // Clean menu pulses decoded here (PS/2 plus this block's UART receiver).
  // The board top routes these to the SD/FAT loader while the menu is active.
  output logic         menu_up_o,
  output logic         menu_down_o,
  output logic         menu_page_up_o,
  output logic         menu_page_down_o,
  output logic         menu_home_o,
  output logic         menu_end_o,
  output logic         menu_enter_o,
  output logic         menu_rescan_o,
  output logic         menu_cancel_o,
  // DEBUG sub-view: 0 = registers, 1 = MEMORY dump.
  output logic         mem_view_o,
  // Test/status observability: source queues empty and pixel domain ready.
  output logic         print_idle_o,
  output logic         term_idle_o,
  output logic         vid_ready_o
);
  import besm6_video_pkg::*;

  localparam int DBG_W    = 575;   // $bits(besm6_video_dbg_t)
  localparam int MENU_W   = 8*88 + 8 + 8 + 8 + 3 + 1;
  localparam int BUNDLE_W = DBG_W + 64 + 64 + 2 + 5 + MENU_W + 1;  // + mem_view

  // ---------------------------------------------------------------------
  // SoC-domain cycle counter (the video status page shows it live).
  // ---------------------------------------------------------------------
  logic [63:0] cycles_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      cycles_q <= 64'd0;
    else
      cycles_q <= cycles_q + 64'd1;
  end

  // ---------------------------------------------------------------------
  // Keyboard front-end (all in the SoC clock domain).
  // ---------------------------------------------------------------------
  logic [1:0] ui_page;
  logic [2:0] ui_key_pressed;
  logic       ui_reset_req;

  besm6_ui_keys #(
    .DEBOUNCE_CYCLES(KEY_DEBOUNCE),
    .ACTIVE_LOW    (1'b1)
  ) u_ui_keys (
    .clk          (clk),
    .rst          (rst),
    .key_i        (key_i),
    .reset_key_i  (1'b1),
    .page_sel_o   (ui_page),
    .key_pressed_o(ui_key_pressed),
    .reset_req_o  (ui_reset_req)
  );

  logic       ps2_key_valid;
  logic [7:0] ps2_key_code;
  logic       ps2_key_ext;
  logic       ps2_key_release;
  logic       ps2_frame_error;

  besm6_ps2_rx #(
    .FILTER_CYCLES(2)
  ) u_ps2_rx (
    .clk          (clk),
    .rst          (rst),
    .ps2_clk_i    (ps2_clk_i),
    .ps2_data_i   (ps2_data_i),
    .key_valid_o  (ps2_key_valid),
    .key_code_o   (ps2_key_code),
    .key_ext_o    (ps2_key_ext),
    .key_release_o(ps2_key_release),
    .frame_error_o(ps2_frame_error)
  );

  logic [1:0] uart_page;
  logic [1:0] uart_page_key;
  logic       uart_page_key_valid;
  logic [2:0] uart_nav;
  logic       uart_nav_valid;
  logic [7:0] uart_char;
  logic       uart_char_valid;
  logic [2:0] uart_special;
  logic       uart_special_valid;
  logic       uart_menu_up;
  logic       uart_menu_down;
  logic       uart_menu_page_up;
  logic       uart_menu_page_down;
  logic       uart_menu_home;
  logic       uart_menu_end;
  logic       uart_menu_enter;
  logic       uart_menu_rescan;
  logic       uart_menu_cancel;
  logic [7:0] uart_raw;
  logic       uart_raw_valid;
  logic       uart_frame_error;

  besm6_uart_key #(
    .CLK_HZ(CLK_HZ),
    .BAUD  (UART_BAUD),
    .DIV_W (UART_DIV_W)
  ) u_uart_key (
    .clk            (clk),
    .rst            (rst),
    .uart_rx_i       (uart_rx_i),
    .page_sel_o      (uart_page),
    .page_key_o      (uart_page_key),
    .page_key_valid_o(uart_page_key_valid),
    .nav_o           (uart_nav),
    .nav_valid_o     (uart_nav_valid),
    .char_o          (uart_char),
    .char_valid_o    (uart_char_valid),
    .special_o       (uart_special),
    .special_valid_o (uart_special_valid),
    .menu_up_o       (uart_menu_up),
    .menu_down_o     (uart_menu_down),
    .menu_page_up_o  (uart_menu_page_up),
    .menu_page_down_o(uart_menu_page_down),
    .menu_home_o     (uart_menu_home),
    .menu_end_o      (uart_menu_end),
    .menu_enter_o    (uart_menu_enter),
    .menu_rescan_o   (uart_menu_rescan),
    .menu_cancel_o   (uart_menu_cancel),
    .raw_o           (uart_raw),
    .raw_valid_o     (uart_raw_valid),
    .frame_error_o   (uart_frame_error)
  );

  // ---------------------------------------------------------------------
  // SoC-domain keyboard event combiner (PS/2 ASCII, page, terminal stream).
  // ---------------------------------------------------------------------
  logic [1:0] page_q;
  logic [7:0] term_char_src;
  logic       term_we_src;
  logic [2:0] nav_src;
  logic       nav_valid_src;
  logic [7:0] mem_key_src;
  logic       mem_key_valid_src;
  logic       mem_view_src;

  besm6_tang_input u_input (
    .clk              (clk),
    .rst              (rst),
    .uart_page_key    (uart_page_key),
    .uart_page_key_valid(uart_page_key_valid),
    .uart_nav         (uart_nav),
    .uart_nav_valid   (uart_nav_valid),
    .uart_special     (uart_special),
    .uart_special_valid(uart_special_valid),
    .uart_char        (uart_char),
    .uart_char_valid  (uart_char_valid),
    .uart_menu_up       (uart_menu_up),
    .uart_menu_down     (uart_menu_down),
    .uart_menu_page_up  (uart_menu_page_up),
    .uart_menu_page_down(uart_menu_page_down),
    .uart_menu_home     (uart_menu_home),
    .uart_menu_end      (uart_menu_end),
    .uart_menu_enter    (uart_menu_enter),
    .uart_menu_rescan   (uart_menu_rescan),
    .uart_menu_cancel   (uart_menu_cancel),
    .ps2_key_valid    (ps2_key_valid),
    .ps2_key_code     (ps2_key_code),
    .ps2_key_ext      (ps2_key_ext),
    .ps2_key_release  (ps2_key_release),
    .ui_key_pressed   (ui_key_pressed),
    .page_sel_o       (page_q),
    .term_char_o      (term_char_src),
    .term_we_o        (term_we_src),
    .menu_up_o        (menu_up_o),
    .menu_down_o      (menu_down_o),
    .menu_page_up_o   (menu_page_up_o),
    .menu_page_down_o (menu_page_down_o),
    .menu_home_o      (menu_home_o),
    .menu_end_o       (menu_end_o),
    .menu_enter_o     (menu_enter_o),
    .menu_rescan_o    (menu_rescan_o),
    .menu_cancel_o    (menu_cancel_o),
    .nav_o            (nav_src),
    .nav_valid_o      (nav_valid_src),
    .mem_key_o        (mem_key_src),
    .mem_key_valid_o  (mem_key_valid_src),
    .mem_view_o       (mem_view_src)
  );

  assign mem_view_o = mem_view_src;

  assign page_sel_o = page_q;

  // ---------------------------------------------------------------------
  // Video-domain reset: assert asynchronously from either reset, release
  // synchronously to vid_clk_i and stretch a few cycles.
  // ---------------------------------------------------------------------
  logic vid_rst_async;
  assign vid_rst_async = vid_rst_i | rst;

  // Replicate the pixel-domain reset synchronizer.  The routed 8.33 MHz
  // netlist had one vid_rst net with ~2.6k loads (the video core plus the
  // bundled-data / character CDC destinations).  All copies are clocked by
  // vid_clk_i and asynchronously asserted by the same vid_rst_async, so they
  // release on the same pixel-clock edge; only the physical fan-out changes.
  localparam int VID_RST_COPIES = 4;
  logic [VID_RST_COPIES-1:0] vid_rst_copy;

  genvar vid_rst_gi;
  generate
    for (vid_rst_gi = 0; vid_rst_gi < VID_RST_COPIES; vid_rst_gi++) begin
      : g_vid_rst_sync
      (* keep = "true" *) besm6_reset_sync u_sync (
        .clk       (vid_clk_i),
        .rst_async (vid_rst_async),
        .rst_o     (vid_rst_copy[vid_rst_gi])
      );
    end
  endgenerate

  wire vid_rst        = vid_rst_copy[0];  // scroll/ready/dump control
  wire vid_rst_bundle = vid_rst_copy[1];  // status bundle CDC
  wire vid_rst_fifo   = vid_rst_copy[2];  // dump/print/term FIFO CDC
  wire vid_rst_video  = vid_rst_copy[3];  // besm6_video_text core

  // ---------------------------------------------------------------------
  // ACPU scrollback keys: PgUp/PgDn/Home/End while page 0 is visible.
  // The keys are SoC-domain pulses, so stretch them to a level and pass a
  // 4-bit request through two pixel-clock flops; the rising edge in the
  // pixel domain becomes a one-cycle scroll pulse.
  // ---------------------------------------------------------------------
  logic [3:0]  acpu_key_src;
  logic [3:0]  acpu_scr_req_q;
  logic [12:0] acpu_scr_cnt_q;
  logic [3:0]  acpu_scr_meta_q;
  logic [3:0]  acpu_scr_sync_q;
  logic [3:0]  acpu_scr_prev_q;
  logic [3:0]  acpu_key_pulse;

  assign acpu_key_src = {
    menu_end_o     && (page_q == 2'd0) && !menu_active_i,
    menu_home_o    && (page_q == 2'd0) && !menu_active_i,
    menu_page_down_o && (page_q == 2'd0) && !menu_active_i,
    menu_page_up_o && (page_q == 2'd0) && !menu_active_i
  };

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      acpu_scr_req_q <= 4'd0;
      acpu_scr_cnt_q <= 13'd0;
    end else if (|acpu_key_src) begin
      acpu_scr_req_q <= acpu_key_src;
      acpu_scr_cnt_q <= 13'd4095;
    end else if (acpu_scr_cnt_q != 13'd0) begin
      acpu_scr_cnt_q <= acpu_scr_cnt_q - 13'd1;
      if (acpu_scr_cnt_q == 13'd1)
        acpu_scr_req_q <= 4'd0;
    end
  end

  always_ff @(posedge vid_clk_i or posedge vid_rst) begin
    if (vid_rst) begin
      acpu_scr_meta_q <= 4'd0;
      acpu_scr_sync_q <= 4'd0;
      acpu_scr_prev_q <= 4'd0;
    end else begin
      acpu_scr_meta_q <= acpu_scr_req_q;
      acpu_scr_sync_q <= acpu_scr_meta_q;
      acpu_scr_prev_q <= acpu_scr_sync_q;
    end
  end
  assign acpu_key_pulse = acpu_scr_sync_q & ~acpu_scr_prev_q;

  // The video core initializes its page storage for 1920 (80x24 compact),
  // 2240 (80x28 full), 3072 (128x24 compact) or 5888 (128x46 full) pixel
  // clocks after reset.  Gate CDC consumption for a margin that covers the
  // selected geometry; the 80x30 profile keeps the original 4096-clock guard
  // so existing integration timing is unchanged.
  localparam logic [12:0] VID_READY_LIMIT = WIDE128 ? 13'd8191 : 13'd4095;
  logic [12:0] vid_ready_cnt_q;
  logic        vid_ready;

  always_ff @(posedge vid_clk_i) begin
    if (vid_rst) begin
      vid_ready_cnt_q <= 13'd0;
      vid_ready       <= 1'b0;
    end else if (!vid_ready) begin
      if (vid_ready_cnt_q == VID_READY_LIMIT)
        vid_ready <= 1'b1;
      else
        vid_ready_cnt_q <= vid_ready_cnt_q + 13'd1;
    end
  end
  assign vid_ready_o = vid_ready;

  // ---------------------------------------------------------------------
  // Status/debug bundle source and CDC.
  // ---------------------------------------------------------------------
  besm6_video_dbg_t dbg_src;
  always_comb begin
    dbg_src           = '0;
    dbg_src.a         = a_i;
    dbg_src.y         = y_i;
    dbg_src.k         = k_i;
    dbg_src.h         = h_i;
    dbg_src.opcode    = opcode_i;
    dbg_src.pte       = pte_i;
    dbg_src.m         = m_i;
    dbg_src.pc        = pc_i;
    dbg_src.ea        = ea_i;
    dbg_src.r         = r_i;
    dbg_src.irq       = irq_i;
    dbg_src.stage     = stage_i;
    dbg_src.c_o       = c_i;
    dbg_src.c_active  = c_active_i;
    dbg_src.mmu_fault = mmu_fault_i;
  end

  logic [MENU_W-1:0] menu_src;
  assign menu_src = {menu_names_i, menu_job_count_i, menu_selected_i,
                     menu_page_i, menu_state_i, menu_active_i};

  logic [BUNDLE_W-1:0] bundle_src;
  assign bundle_src = {dbg_src, retired_i, cycles_q, page_q,
                       core_mode_i, halt_i, trap_i, sd_ok_i, fat_ok_i,
                       menu_src, mem_view_src};

  logic [11:0] bundle_div_q;
  logic        bundle_tick;
  logic [1:0]  page_sent_q;
  logic [MENU_W-1:0] menu_sent_q;
  logic        page_changed;
  logic        mem_view_sent_q;
  logic        mem_view_changed;
  logic        bundle_send;
  logic [2:0]  bundle_gap_q;

  assign bundle_tick  = (bundle_div_q == 12'd0);
  // A cursor move, scan update, page change or DEBUG sub-view change is a
  // "page change" for CDC scheduling: it must not wait for the 4096-clock
  // tick, but it still goes through the same gap counter so two toggles are
  // never adjacent.
  assign page_changed     = (page_q != page_sent_q) ||
                            (menu_src != menu_sent_q);
  assign mem_view_changed = (mem_view_src != mem_view_sent_q);
  // Two src_send pulses must never be adjacent: the destination toggle has to
  // stay stable for several pixel clocks or a slower pixel domain can miss it.
  // A page change that collides with the 4096-clock tick waits for the gap
  // counter instead of forming a one-SoC-clock toggle pulse.
  assign bundle_send  = (bundle_tick | page_changed | mem_view_changed) &&
                        (bundle_gap_q == 3'd0);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      bundle_div_q    <= 12'd4095;
      page_sent_q     <= 2'd0;
      menu_sent_q     <= {MENU_W{1'b0}};
      mem_view_sent_q <= 1'b0;
      bundle_gap_q    <= 3'd0;
    end else begin
      bundle_div_q <= bundle_tick ? 12'd4095 : (bundle_div_q - 12'd1);
      if (bundle_send) begin
        page_sent_q     <= page_q;
        menu_sent_q     <= menu_src;
        mem_view_sent_q <= mem_view_src;
        bundle_gap_q    <= 3'd7;
      end else if (bundle_gap_q != 3'd0) begin
        bundle_gap_q <= bundle_gap_q - 3'd1;
      end
    end
  end

  logic [BUNDLE_W-1:0] bundle_dst;
  logic                bundle_valid;

  besm6_cdc_bundle #(
    .WIDTH(BUNDLE_W)
  ) u_status_cdc (
    .src_clk (clk),
    .src_rst (rst),
    .src_data(bundle_src),
    .src_send(bundle_send),
    .dst_clk (vid_clk_i),
    .dst_rst (vid_rst_bundle),
    .dst_data(bundle_dst),
    .dst_valid(bundle_valid)
  );

  besm6_video_dbg_t dbg_vid;
  logic [63:0]      retired_vid;
  logic [63:0]      cycles_vid;
  logic [1:0]       page_vid;
  logic             core_mode_vid;
  logic             halt_vid;
  logic             trap_vid;
  logic             sd_ok_vid;
  logic             fat_ok_vid;
  logic             mem_view_vid;
  logic [574:0]     dbg_flat;
  logic [MENU_W-1:0] menu_vid;
  logic [8*88-1:0]  menu_names_vid;
  logic [7:0]       menu_job_count_vid;
  logic [7:0]       menu_selected_vid;
  logic [7:0]       menu_page_vid;
  logic [2:0]       menu_state_vid;
  logic             menu_active_vid;
  logic [1:0]       display_page;

  assign {dbg_vid, retired_vid, cycles_vid, page_vid,
          core_mode_vid, halt_vid, trap_vid, sd_ok_vid, fat_ok_vid,
          menu_vid, mem_view_vid} = bundle_dst;
  assign dbg_flat = dbg_vid;

  assign {menu_names_vid, menu_job_count_vid, menu_selected_vid,
          menu_page_vid, menu_state_vid, menu_active_vid} = menu_vid;

  // The boot menu is the selection screen: it overrides the user page until
  // the loader has handed the card to the SoC.  Afterwards the normal
  // ACPU/TERM/DEBUG page selection is visible again.
  assign display_page = menu_active_vid ? 2'd3 : page_vid;

  // ---------------------------------------------------------------------
  // Memory-dump window: SoC-side scan engine -> word CDC -> pixel RAM.
  //
  // The 26-word window is sent as an ordered HEADER/DATA/COMMIT stream.  The
  // pixel domain writes the inactive bank and switches only on COMMIT, so a
  // partial scan is never visible.  Both banks live in one small inferable
  // BSRAM (2 x 26 x 48 bits).
  // ---------------------------------------------------------------------
  localparam int DUMP_WPR   = WIDE128 ? 5 : 3;
  localparam int DUMP_ROWS  = WIDE128 ? 24 : 16;
  localparam int DUMP_WORDS = DUMP_WPR * DUMP_ROWS;
  localparam int DUMP_IDX_W = (DUMP_WORDS <= 64) ? 6 : 7;
  localparam int DUMP_RAM_AW = (2 * DUMP_WORDS <= 128) ? 7 : 8;
  localparam int DUMP_FIFO_W = 51;  // {kind[1:0], bank, data[47:0]}

  logic        dump_fifo_we;
  logic [50:0] dump_fifo_wdata;
  logic        dump_fifo_full;
  logic        dump_fifo_valid;
  logic [50:0] dump_fifo_rdata;
  logic        dump_busy;
  logic [3:0]  dump_m_sel;

  besm6_debug_mem #(
    .WORDS    (MEM_WORDS),
    .ADDR_W   (MEM_ADDR_W),
    .WPR      (DUMP_WPR),
    .ROWS     (DUMP_ROWS)
  ) u_debug_mem (
    .clk        (clk),
    .rst        (rst),
    .active_i   ((page_q == 2'd2) && mem_view_src),
    .nav_valid_i(nav_valid_src),
    .nav_i      (nav_src),
    .key_valid_i(mem_key_valid_src),
    .key_i      (mem_key_src),
    .pc_i       (pc_i),
    .ea_i       (ea_i),
    .m_i        (m_i),
    .mem_req_o  (dbg_mem_req_o),
    .mem_addr_o (dbg_mem_addr_o),
    .mem_ack_i  (dbg_mem_ack_i),
    .mem_rdata_i(dbg_mem_rdata_i),
    .fifo_we_o  (dump_fifo_we),
    .fifo_data_o(dump_fifo_wdata),
    .fifo_full_i(dump_fifo_full),
    .busy_o     (dump_busy),
    .m_sel_o    (dump_m_sel)
  );

  besm6_cdc_word_fifo #(
    .WIDTH (DUMP_FIFO_W),
    .ADDR_W(2)
  ) u_dump_fifo (
    .src_clk (clk),
    .src_rst (rst),
    .src_we  (dump_fifo_we),
    .src_data(dump_fifo_wdata),
    .src_full(dump_fifo_full),
    .src_idle(),
    .dst_clk (vid_clk_i),
    .dst_rst (vid_rst_fifo),
    .dst_ready(1'b1),
    .dst_valid(dump_fifo_valid),
    .dst_data (dump_fifo_rdata)
  );

  logic [47:0] dump_ram [0:2*DUMP_WORDS-1];
  logic [47:0] dump_q;
  logic [6:0]  dump_idx;
  logic [DUMP_IDX_W-1:0] dump_wr_idx;
  logic        dump_pend_bank;
  logic        dump_rd_bank;
  logic [16:0] dump_pend_base;
  logic [16:0] dump_base_q;
  logic        dump_ready_q;
  logic [1:0]  dump_kind;
  logic        dump_bank;
  logic [47:0] dump_data;
  logic [DUMP_RAM_AW-1:0] dump_waddr;
  logic [DUMP_RAM_AW-1:0] dump_raddr;

  assign dump_kind = dump_fifo_rdata[50:49];
  assign dump_bank = dump_fifo_rdata[48];
  assign dump_data = dump_fifo_rdata[47:0];
  // Two banks of DUMP_WORDS words.  DUMP_WORDS is not a power of two, so use
  // an arithmetic bank offset rather than {bank, index}.
  assign dump_waddr = dump_pend_bank
                      ? (DUMP_RAM_AW'(DUMP_WORDS) +
                         {{(DUMP_RAM_AW-DUMP_IDX_W){1'b0}}, dump_wr_idx})
                      : {{(DUMP_RAM_AW-DUMP_IDX_W){1'b0}}, dump_wr_idx};
  assign dump_raddr = dump_rd_bank
                      ? (DUMP_RAM_AW'(DUMP_WORDS) +
                         {{(DUMP_RAM_AW-DUMP_IDX_W){1'b0}},
                          dump_idx[DUMP_IDX_W-1:0]})
                      : {{(DUMP_RAM_AW-DUMP_IDX_W){1'b0}},
                         dump_idx[DUMP_IDX_W-1:0]};

  // RAM read/write process: no reset on the array (BSRAM inference).
  always_ff @(posedge vid_clk_i) begin
    if (dump_fifo_valid && (dump_kind == 2'd0))
      dump_ram[dump_waddr] <= dump_data;
    dump_q <= dump_ram[dump_raddr];
  end

  always_ff @(posedge vid_clk_i) begin
    if (vid_rst) begin
      dump_wr_idx    <= {DUMP_IDX_W{1'b0}};
      dump_pend_bank <= 1'b0;
      dump_rd_bank   <= 1'b0;
      dump_pend_base <= 17'd0;
      dump_base_q    <= 17'd0;
      dump_ready_q   <= 1'b0;
    end else if (dump_fifo_valid) begin
      if (dump_kind == 2'd0) begin
        dump_wr_idx <= dump_wr_idx + {{(DUMP_IDX_W-1){1'b0}}, 1'b1};
      end else if (dump_kind == 2'd1) begin
        dump_pend_bank <= dump_bank;
        dump_pend_base <= dump_fifo_rdata[16:0];
        dump_wr_idx    <= {DUMP_IDX_W{1'b0}};
      end else if (dump_kind == 2'd2) begin
        dump_rd_bank <= dump_pend_bank;
        dump_base_q  <= dump_pend_base;
        dump_ready_q <= 1'b1;
      end
    end
  end

  // ---------------------------------------------------------------------
  // Character queues (SoC -> pixel clock; one word per toggle handshake).
  // ---------------------------------------------------------------------
  logic        print_we_vid;
  logic [7:0]  print_char_vid;
  logic        term_we_vid;
  logic [7:0]  term_char_vid;
  logic        print_fifo_full;
  logic        term_fifo_full;

  besm6_cdc_char_fifo #(
    .ADDR_W(4)
  ) u_print_cdc (
    .src_clk (clk),
    .src_rst (rst),
    .src_we  (print_we_i),
    .src_data(print_char_i),
    .src_full(print_fifo_full),
    .src_idle(print_idle_o),
    .dst_clk (vid_clk_i),
    .dst_rst (vid_rst_fifo),
    .dst_ready(vid_ready),
    .dst_valid(print_we_vid),
    .dst_data (print_char_vid)
  );

  besm6_cdc_char_fifo #(
    .ADDR_W(4)
  ) u_term_cdc (
    .src_clk (clk),
    .src_rst (rst),
    .src_we  (term_we_src),
    .src_data(term_char_src),
    .src_full(term_fifo_full),
    .src_idle(term_idle_o),
    .dst_clk (vid_clk_i),
    .dst_rst (vid_rst_fifo),
    // In compact mode the terminal page shares the text storage with the print
    // page and only accepts term writes while page 1 is selected.  The source
    // queue holds typed bytes until then instead of dropping them.
    .dst_ready(vid_ready && (!COMPACT_PAGES || (page_vid == 2'd1))),
    .dst_valid(term_we_vid),
    .dst_data (term_char_vid)
  );

  // ---------------------------------------------------------------------
  // The video core.
  // ---------------------------------------------------------------------
  besm6_video_text #(
    .H_VISIBLE    (H_VISIBLE),
    .H_FRONT      (H_FRONT),
    .H_SYNC       (H_SYNC),
    .H_BACK       (H_BACK),
    .V_VISIBLE    (V_VISIBLE),
    .V_FRONT      (V_FRONT),
    .V_SYNC       (V_SYNC),
    .V_BACK       (V_BACK),
    .CLK_HZ       (VID_CLK_HZ),
    .WIDE128      (WIDE128),
    .COMPACT_PAGES(COMPACT_PAGES),
    .MEM_ADDR_W   (MEM_ADDR_W)
  ) u_video (
    .clk         (vid_clk_i),
    .rst         (vid_rst_video),
    .clk_hz_i    (32'(VID_CLK_HZ)),
    .page_sel_i  (display_page),
    .mem_view_i  (mem_view_vid),
    .menu_names_i    (menu_names_vid),
    .menu_job_count_i(menu_job_count_vid),
    .menu_selected_i (menu_selected_vid),
    .menu_page_i     (menu_page_vid),
    .menu_state_i    (menu_state_vid),
    .print_char_i(print_char_vid),
    .print_we_i  (print_we_vid),
    .term_char_i (term_char_vid),
    .term_we_i   (term_we_vid),
    .scroll_pgup_i(acpu_key_pulse[0]),
    .scroll_pgdn_i(acpu_key_pulse[1]),
    .scroll_home_i(acpu_key_pulse[2]),
    .scroll_end_i (acpu_key_pulse[3]),
    .retired_i   (retired_vid),
    .cycles_i    (cycles_vid),
    .core_mode_i (core_mode_vid),
    .halt_i      (halt_vid),
    .trap_i      (trap_vid),
    .sd_ok_i     (sd_ok_vid),
    .fat_ok_i    (fat_ok_vid),
    .dbg_i       (dbg_flat),
    .dump_base_i (dump_base_q),
    .dump_rdata_i(dump_q),
    .dump_valid_i(dump_ready_q),
    .dump_idx_o  (dump_idx),
    .pclk        (pclk_o),
    .hsync       (hsync_o),
    .vsync       (vsync_o),
    .de          (de_o),
    .rgb         (rgb_o)
  );

  // Keep the remaining status inputs referenced for synthesis/lint.
  logic unused_src;
  assign unused_src = ui_page[0] ^ ui_page[1] ^ ui_reset_req ^
                      uart_page[0] ^ uart_page[1] ^
                      uart_raw[0] ^ uart_raw_valid ^ uart_frame_error ^
                      ps2_frame_error ^ bundle_valid ^
                      print_fifo_full ^ term_fifo_full ^
                      dump_busy ^ dump_m_sel[0] ^ dump_fifo_valid;

endmodule

`endif  // BESM6_TANG_VIDEO_UI_SV
