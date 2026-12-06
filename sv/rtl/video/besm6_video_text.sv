// besm6_video_text -- platform-agnostic text video / UI core.
//
// Output is a clean pixel stream for a later VGA or HDMI PHY:
//
//   pclk   pixel clock (the module clock)
//   hsync  horizontal sync, active low (VGA polarity)
//   vsync  vertical sync, active low (VGA polarity)
//   de     display enable (visible pixel)
//   rgb    24-bit RGB, 8 bits per component
//
// The generator defaults to 640x480@60 with the standard 25.175 MHz VGA
// timing.  The timing parameters may be reduced for simulation.  Two character
// geometries are selectable:
//
//   WIDE128 = 0 (default)  80x30 cells of 8x16 pixels (original core).
//   WIDE128 = 1            128x48 cells of 5x10 pixels.  A 640-pixel line is
//                          exactly 128 cells and 480 lines are exactly 48
//                          cells; the glyph is the original 5x7 pattern with a
//                          3-row vertical gap.  The АЦПУ page is 128 columns
//                          wide and a 128-character record fills one row with
//                          no 80-column fold.
//
// UI pages (selected with page_sel_i):
//   0  ACPU  -- printer page, fed by print_char_i/print_we_i.  The input is
//              the GOST stream produced by besm6_print: 0xFE is end of line,
//              0xFD is form feed, everything else is a GOST display code.
//              GOST is transliterated to printable ASCII for the bitmap font.
//   1  TERM  -- terminal page, fed by term_char_i/term_we_i.  The input is
//              8-bit ASCII.  LF/CR start a new line, BS backs up, TAB advances
//              to the next 8-column stop, FF clears the page, DEL is backspace.
//              A visible reverse-video cursor follows the write position.
//   2  DEBUG -- one register per line: A, Y, R (six bits + octal), C (15-bit
//              value + ACT), K, H, M0..M15, then auxiliary PC/EA/STG/IRQ/MMU,
//              IR/PTE, RET/CYC, CPI/halt/trap/page.  mem_view_i=1 selects the
//              MEMORY dump sub-view (3 words x 16 rows at 80x30, 5 x 24 at
//              128x48).  It never writes memory.
//   3  MENU  -- boot file menu: title, SD/FAT job/`.DUB` list, `>` cursor,
//              key footer and scan/load status.  The list/cursor snapshot is
//              supplied by the board wrapper after a bundled-data CDC.
//
// Top two character rows are the status area; page text occupies the remaining
// rows (28 rows at 80x30, 46 rows at 128x48).  The page memories are circular
// row rings, so scrolling is O(1) and a new bottom line is invalidated with an
// 8-bit generation tag instead of a full-page erase.
//
// The canonical framebuffer is FB_COLS x FB_ROWS x 16 bits (character +
// attribute) and is inferred as block RAM: one clock, one write port, one read
// port, no asynchronous reset inside the storage process.  Page text buffers
// use the same discipline.  The renderer rewrites the framebuffer during
// vertical blanking, so the visible picture is stable while it is scanned.
//
// All UI inputs are synchronous to clk (the pixel clock).  A CPU-side wrapper
// must synchronize character writes and status/debug fields into this domain.
`ifndef BESM6_VIDEO_TEXT_SV
`define BESM6_VIDEO_TEXT_SV

module besm6_video_text
#(
  // 640x480@60 VGA.  These are pixel counts, not time units.
  parameter int H_VISIBLE = 640,
  parameter int H_FRONT   = 16,
  parameter int H_SYNC    = 96,
  parameter int H_BACK    = 48,
  parameter int V_VISIBLE = 480,
  parameter int V_FRONT   = 10,
  parameter int V_SYNC    = 2,
  parameter int V_BACK    = 33,
  parameter int CLK_HZ    = 25175000,
  parameter logic [23:0] RGB_STATUS_BG = 24'h000060,
  // 0 = 80x30 cells of 8x16 pixels (original, default).
  // 1 = 128x48 cells of 5x10 pixels (1.5x smaller text, 128-column АЦПУ page).
  parameter bit WIDE128 = 1'b0,
  // 0 = full three-page history (framebuffer + ACPU/TERM rings),
  // 1 = compact single 24-row text page shared by ACPU/TERM.  Debug is
  //     always generated from the live bundle.  In WIDE128 mode the compact
  //     page is 128x24 and is a 138K option, not the 5-BSRAM 60B profile.
  parameter bit COMPACT_PAGES = 1'b0,
  // ACPU scrollback: how many visible-page rings the text ring retains.
  // 1 = the old depth (no off-screen history); 2 = one extra ring (92 rows at
  // 128x48, 56 rows at 80x30 full).  Compact mode always uses one ring.
  parameter int ACPU_HIST_PAGES = 2,
  // Address width of the memory view.  Main-memory profiles use 15/16/17
  // bits (5/6 octal digits); a 21-bit media view would use 7.
  parameter int MEM_ADDR_W = 15
) (
  input  logic        clk,
  input  logic        rst,

  // 1 Hz time base.  0 selects the CLK_HZ parameter.
  input  logic [31:0] clk_hz_i,

  // Page selection and character streams.
  input  logic [1:0]  page_sel_i,
  // DEBUG sub-view: 0 = registers, 1 = MEMORY dump.  Page 3 is MENU (owned by
  // the arrow-menu integration); MEMORY is not a fourth top-level page.
  input  logic        mem_view_i = 1'b0,
  input  logic [7:0]  print_char_i,
  input  logic        print_we_i,
  input  logic [7:0]  term_char_i,
  input  logic        term_we_i,
  // ACPU scrollback keys (one-cycle pulses in the pixel-clock domain).  They
  // only act while page 0 is selected; MENU/DEBUG keep their own key paths.
  input  logic        scroll_pgup_i = 1'b0,
  input  logic        scroll_pgdn_i = 1'b0,
  input  logic        scroll_home_i = 1'b0,
  input  logic        scroll_end_i  = 1'b0,

  // Status inputs.
  input  logic [63:0] retired_i,
  input  logic [63:0] cycles_i,
  input  logic        core_mode_i,   // 0 = GOLDEN, 1 = PIPE
  input  logic        halt_i,
  input  logic        trap_i,
  input  logic        sd_ok_i,
  input  logic        fat_ok_i,

  // Boot-file menu snapshot (SoC domain; the board wrapper CDC's this into
  // the pixel domain).  Page 3 renders it as the MENU page.
  input  logic [8*88-1:0] menu_names_i, // eight 88-bit raw 8.3 names
  input  logic [7:0]   menu_job_count_i,
  input  logic [7:0]   menu_selected_i,
  input  logic [7:0]   menu_page_i,     // first visible slot
  input  logic [2:0]   menu_state_i,    // 0 idle,1 scan,2 menu,3 div,4 load,5 done,6 err,7 cancel

  // Compact debug bundle (see besm6_video_pkg.sv).
  input  logic [574:0] dbg_i,

  // Memory-dump window (pixel domain).  The integration owns the safe CDC and
  // places the committed 80-word snapshot in a small pixel-clock RAM.  These
  // inputs are already synchronous to clk.
  input  logic [16:0] dump_base_i  = 17'd0,
  input  logic [47:0] dump_rdata_i = 48'd0,
  input  logic        dump_valid_i = 1'b0,
  output logic [6:0]  dump_idx_o,

  // Pixel stream for the PHY.
  output logic        pclk,
  output logic        hsync,
  output logic        vsync,
  output logic        de,
  output logic [23:0] rgb
);

  // Flat debug bundle, matching besm6_video_pkg::besm6_video_dbg_t:
  //   [574:527] a, [526:479] y, [478:431] k, [430:383] h,
  //   [382:335] opcode, [334:287] pte, [286:62] M0..M14,
  //   [61:47] pc, [46:32] ea, [31:26] r, [25:20] irq, [19:17] stage,
  //   [16:2] c_o (15-bit register C), [1] c_active, [0] mmu_fault.
  wire [47:0]  dbg_a          = dbg_i[574:527];
  wire [47:0]  dbg_y          = dbg_i[526:479];
  wire [47:0]  dbg_k          = dbg_i[478:431];
  wire [47:0]  dbg_h          = dbg_i[430:383];
  wire [47:0]  dbg_opcode     = dbg_i[382:335];
  wire [47:0]  dbg_pte        = dbg_i[334:287];
  wire [224:0] dbg_m          = dbg_i[286:62];
  wire [14:0]  dbg_pc         = dbg_i[61:47];
  wire [14:0]  dbg_ea         = dbg_i[46:32];
  wire [5:0]   dbg_r          = dbg_i[31:26];
  wire [5:0]   dbg_irq        = dbg_i[25:20];
  wire [2:0]   dbg_stage      = dbg_i[19:17];
  wire [14:0]  dbg_c_o        = dbg_i[16:2];
  wire         dbg_c_active   = dbg_i[1];
  wire         dbg_mmu_fault  = dbg_i[0];

  localparam int H_TOTAL = H_VISIBLE + H_FRONT + H_SYNC + H_BACK;
  localparam int V_TOTAL = V_VISIBLE + V_FRONT + V_SYNC + V_BACK;

  // Character cell geometry.  Both modes are exact at 640x480: 80*8 = 128*5
  // = 640 and 30*16 = 48*10 = 480.  A testbench may shrink the visible area,
  // but the cell grid and framebuffer remain these dimensions.
  localparam int CELL_W = WIDE128 ? 5 : 8;
  localparam int CELL_H = WIDE128 ? 10 : 16;

  localparam int FB_COLS = WIDE128 ? 128 : 80;
  localparam int FB_ROWS = WIDE128 ? 48 : 30;
  localparam int FB_CELLS = FB_COLS * FB_ROWS;

  localparam int TEXT_TOP = 2;      // first text row below the status area
  localparam int PAGE_COLS = FB_COLS;
  localparam int PAGE_ROWS = FB_ROWS - TEXT_TOP;  // rows 2..29 or 2..47
  localparam int PAGE_CELLS = PAGE_COLS * PAGE_ROWS;
  localparam int PAGE_ADDR_W = $clog2(PAGE_CELLS);
  localparam int FB_ADDR_W = $clog2(FB_CELLS);

  // 6 bits cover 0..47 (WIDE128) and 5 bits were enough for 0..29.
  // 7 bits cover both 80 and 128 columns.
  localparam int ROW_W = 6;
  localparam int COL_W = 7;
  localparam int ROW_SUM_W = ROW_W + 1;  // ring wrap sum
  localparam int COL_SUM_W = COL_W + 1;  // tab stop / 128 compare

  // Compact mode: one shared text page.  24 rows keeps the 80-column 16-bit
  // page at 1920 words, which maps to two FPGA BSRAM blocks in the measured
  // flow.  In WIDE128 the same 24 rows are 128 columns wide; that single-page
  // mode is a 138K option, not the 5-BSRAM 60B profile.
  localparam int CPAGE_ROWS = 24;
  localparam int CPAGE_COLS = WIDE128 ? 128 : 80;
  localparam int CPAGE_CELLS = CPAGE_ROWS * CPAGE_COLS;
  localparam int CPAGE_ADDR_W = $clog2(CPAGE_CELLS);
  localparam int INIT_CELLS = COMPACT_PAGES ? CPAGE_CELLS : PAGE_CELLS;

  // ACPU scrollback ring.  Full mode retains ACPU_HIST_PAGES visible pages;
  // compact mode shares the single CPAGE ring and has no off-screen history.
  // Only the newest PAGE_ROWS rows are displayed; the rest are history.
  localparam int ACPU_PAGES = (ACPU_HIST_PAGES < 1) ? 1 : ACPU_HIST_PAGES;
  localparam int ACPU_ROWS = COMPACT_PAGES ? CPAGE_ROWS : (PAGE_ROWS * ACPU_PAGES);
  localparam int ACPU_CELLS = ACPU_ROWS * PAGE_COLS;
  localparam int ACPU_ADDR_W = $clog2(ACPU_CELLS);
  localparam int ACPU_ROW_W = $clog2(ACPU_ROWS);
  localparam int ACPU_MAX_VIEW = ACPU_ROWS - (COMPACT_PAGES ? CPAGE_ROWS : PAGE_ROWS);
  localparam int ACPU_SCROLL_STEP = (PAGE_ROWS / 2) < 1 ? 1 : (PAGE_ROWS / 2);

  // Memory-dump page geometry.  A grouped-octal 48-bit word is 21 characters.
  // 80 columns fit three words (address + 3*(21+2)); 128 columns fit five.
  // WIDE128 therefore shows 5 words x 24 rows, the 80-column modes 3 x 16.
  localparam int MEM_WPR   = WIDE128 ? 5 : 3;
  localparam int MEM_ROWS  = WIDE128 ? 24 : 16;
  localparam int MEM_WORDS = MEM_WPR * MEM_ROWS;
  localparam int MEM_ADDR_DIGITS = (MEM_ADDR_W <= 15) ? 5 :
                                   (MEM_ADDR_W <= 18) ? 6 : 7;
  localparam int MEM_WORD0 = MEM_ADDR_DIGITS + 2;
  localparam int MEM_WORD_STRIDE = 23;  // 21-char field + 2 spaces
  localparam int MEM_LEGEND_ROW = TEXT_TOP + MEM_ROWS;

  // Character attributes.
  localparam logic [7:0] ATTR_ACPU = 8'h01;  // green
  localparam logic [7:0] ATTR_TERM = 8'h02;  // cyan
  localparam logic [7:0] ATTR_DBG  = 8'h03;  // amber
  localparam logic [7:0] ATTR_MENU = 8'h00;  // light grey
  localparam logic [7:0] ATTR_MENU_SEL = 8'h40; // reverse-video selection
  localparam logic [7:0] ATTR_BAR  = 8'h80;  // status bar
  localparam logic [7:0] ATTR_CUR  = 8'h42;  // reverse-video cursor, cyan
  localparam logic [7:0] SPACE     = 8'h20;

  // ── timing counters ───────────────────────────────────────────────────
  logic [11:0] hc, vc;
  logic [2:0]  hc_d1;
  logic [3:0]  vc_d1;
  logic        hs_d1, hs_d2, vs_d1, vs_d2, de_d1, de_d2;
  logic        hs_now, vs_now, de_now;

  // WIDE128 cell coordinates.  The renderer only needs hc/CELL_W, hc%CELL_W,
  // vc/CELL_H and vc%CELL_H.  CELL_W=5 and CELL_H=10 are not powers of two, so
  // deriving them with combinational / and % instantiates 12-bit constant
  // dividers in the pixel path.  These counters track the same values with a
  // counter increment and a compare instead.  The narrow 80x30 geometry keeps
  // its shift-based derivation (CELL_W=8, CELL_H=16).
  logic [COL_W:0] hc_cell_q;
  logic [2:0]     hc_pix_q;
  logic [ROW_W:0] vc_cell_q;
  logic [3:0]     vc_pix_q;

  `include "video/besm6_video_cell_counters.svh"

  assign hs_now = ~((hc >= 12'(H_VISIBLE + H_FRONT)) &&
                    (hc <  12'(H_VISIBLE + H_FRONT + H_SYNC)));
  assign vs_now = ~((vc >= 12'(V_VISIBLE + V_FRONT)) &&
                    (vc <  12'(V_VISIBLE + V_FRONT + V_SYNC)));
  assign de_now = (hc < 12'(H_VISIBLE)) && (vc < 12'(V_VISIBLE));

  // ── canonical framebuffer: FB_COLS x FB_ROWS cells, {attr, char} ─────
  // Only attr[7] (status bar), attr[6] (cursor), attr[1:0] (palette) and the
  // character are read back.  Store those 12 bits and expand to the legacy
  // 16-bit scan word on read, so the pixel/render mapping is unchanged.
  localparam int FB_STORE_W = 12;
  `include "video/besm6_video_fb_functions.svh"
  logic [FB_STORE_W-1:0] fb [0:FB_CELLS-1];
  logic [FB_ADDR_W-1:0] fb_rd_addr, fb_we_addr;
  /* verilator lint_off UNUSEDSIGNAL */
  logic [15:0] fb_q, fb_wdata;  // attr[5:2] reserved
  /* verilator lint_on UNUSEDSIGNAL */
  logic        fb_we, fb_valid;

  // ── pre-rendered status bar (top two rows) ───────────────────────────
  // The status formatter (time/retired/cycles/CPI/page/flags) is expensive
  // and used to sit in the framebuffer scan path.  Pre-render the 2 x FB_COLS
  // cells into a small single-port RAM during active video; the vblank
  // framebuffer renderer reads the RAM instead of calling status_char.
  localparam int STATUS_COLS  = FB_COLS;
  localparam int STATUS_CELLS = 2 * STATUS_COLS;
  localparam int STATUS_AW    = (STATUS_CELLS <= 1) ? 1 : $clog2(STATUS_CELLS);

  logic [15:0] status_ram [0:STATUS_CELLS-1];
  logic [15:0] status_q;
  logic        status_we, status_re;
  logic [STATUS_AW-1:0] status_waddr, status_raddr;
  logic [15:0] status_wdata;
  logic [7:0]  status_pre_col;
  logic        status_pre_row;

  // Octal digit strings for the 64-bit RET/CYC fields.  A sequential
  // MSB-first extractor fills 22 three-bit digits without a 64-bit barrel
  // shifter in the status formatter.  The arrays update every 44 clocks,
  // far faster than a frame.
  localparam int STATUS_OCT_DIGITS = 22;
  logic [2:0] retired_digits_q [0:STATUS_OCT_DIGITS-1];
  logic [2:0] cycles_digits_q  [0:STATUS_OCT_DIGITS-1];
  logic [65:0] oct_shift_q;
  logic [4:0]  oct_idx_q;
  logic        oct_sel_q;
  logic        oct_ready_q;

  always_ff @(posedge clk) begin
    if (status_we)
      status_ram[status_waddr] <= status_wdata;
  end
  always_ff @(posedge clk) begin
    if (rst)
      status_q <= {ATTR_BAR, SPACE};
    else if (status_re)
      status_q <= status_ram[status_raddr];
  end

  // ── pre-rendered DEBUG/MENU page RAM ─────────────────────────────────
  // debug_char / mem_char / menu_char are wide formatter muxes.  They are
  // evaluated only by the format engine during vblank and stored as
  // {attr, char} cells in one shared page RAM; the pixel scan path reads the
  // RAM exactly like page0/page1.  The RAM is FB_COLS x FB_ROWS cells
  // (128x48 = 98,304 bits) in both geometries; 80x30 uses a smaller array.
  localparam int PAGE_RAM_CELLS = FB_COLS * FB_ROWS;
  localparam int PAGE_RAM_AW    = (PAGE_RAM_CELLS <= 1) ? 1
                                                          : $clog2(PAGE_RAM_CELLS);
  // Two clocks per cell gives the formatter a relaxed path.  The pass starts
  // whenever the framebuffer renderer is idle and a fresh snapshot is needed;
  // the vblank render consumes the completed snapshot.
  localparam int PAGE_PRE_CLKS = 2;

  logic [15:0] page_ram [0:PAGE_RAM_CELLS-1];
  logic [15:0] page_q;
  logic        page_we, page_re;
  logic [PAGE_RAM_AW-1:0] page_waddr, page_raddr;
  logic [15:0] page_wdata;
  logic        page_pre_busy;
  logic [1:0]  page_pre_phase;
  logic        page_needs_ram;
  logic [ROW_W-1:0] page_pre_row;
  logic [COL_W-1:0] page_pre_col;
  logic [15:0] page_pre_data;
  logic        page_pre_pending;
  logic [1:0]  page_pre_kind_q;
  logic [16:0] page_pre_base_q;

  always_ff @(posedge clk) begin
    if (page_we)
      page_ram[page_waddr] <= page_wdata;
  end
  always_ff @(posedge clk) begin
    if (rst)
      page_q <= {ATTR_DBG, SPACE};
    else if (page_re)
      page_q <= page_ram[page_raddr];
  end

  // One octal digit per clock from the most significant end.  A 66-bit
  // shift register holds {2'b0, 64-bit value}; the top three bits are the
  // next digit, so the path is a 3-bit slice, not a variable shifter.
  always_ff @(posedge clk) begin
    if (rst) begin
      oct_shift_q <= {2'b0, retired_i};
      oct_idx_q   <= 5'd0;
      oct_sel_q   <= 1'b0;
      oct_ready_q <= 1'b0;
    end else begin
      if (oct_sel_q == 1'b0)
        retired_digits_q[oct_idx_q] <= oct_shift_q[65:63];
      else
        cycles_digits_q[oct_idx_q] <= oct_shift_q[65:63];

      if (oct_idx_q == 5'(STATUS_OCT_DIGITS - 1)) begin
        if (oct_sel_q)
          oct_ready_q <= 1'b1;
        oct_idx_q   <= 5'd0;
        oct_sel_q   <= ~oct_sel_q;
        oct_shift_q <= oct_sel_q ? {2'b0, retired_i}
                                 : {2'b0, cycles_i};
      end else begin
        oct_idx_q   <= oct_idx_q + 5'd1;
        oct_shift_q <= {oct_shift_q[62:0], 3'b0};
      end
    end
  end

  // A page (or MENU) switch invalidates the visible framebuffer so the old
  // content cannot be scanned.  The next full render pass rewrites every
  // cell, including blank rows below the MENU footer, before fb_valid is set.
  logic [1:0]  fb_page_q;
  logic        fb_page_switch;

  always_ff @(posedge clk) begin
    if (rst)
      fb_page_q <= 2'd0;
    else
      fb_page_q <= page_sel_i;
  end
  assign fb_page_switch = (page_sel_i != fb_page_q);

  // ── page text rings: {generation, palette[1:0], char} ────────────────
  // ACPU retains ACPU_ROWS rows (visible page + history); TERM keeps the
  // original PAGE_ROWS ring.  Full mode stores the 2-bit palette index only;
  // expand to the legacy 24-bit word on read.
  localparam int PG_STORE_W = 18;
  `include "video/besm6_video_pg_functions.svh"
  /* verilator lint_off UNUSEDSIGNAL */
  /* verilator lint_off UNDRIVEN */
  logic [PG_STORE_W-1:0] page0_mem [0:ACPU_CELLS-1];
  logic [PG_STORE_W-1:0] page1_mem [0:PAGE_CELLS-1];
  logic [23:0] p0_q, p1_q;
  logic [ACPU_ADDR_W-1:0] page0_raddr;
  logic [PAGE_ADDR_W-1:0] page1_raddr;
  logic [ACPU_ADDR_W-1:0] p0_waddr;
  logic [PAGE_ADDR_W-1:0] p1_waddr;
  logic [23:0] p0_wdata, p1_wdata;
  logic        p0_we, p1_we;

  logic [ACPU_ROW_W-1:0] top0, p0_view, p0_hist;
  logic [ROW_W-1:0] row0;
  logic [COL_W-1:0] col0;
  logic [ROW_W-1:0] top1, row1;
  logic [COL_W-1:0] col1;
  logic [8*ACPU_ROWS-1:0] phys_gen0;
  logic [8*PAGE_ROWS-1:0] phys_gen1;
  logic [ACPU_ROW_W-1:0] p0_next_top;
  logic [ROW_W-1:0] p0_next_row;
  logic [COL_W-1:0] p0_next_col;
  logic [ROW_W-1:0] p1_next_top, p1_next_row;
  logic [COL_W-1:0] p1_next_col;
  logic        p0_scroll, p1_scroll, p0_ff, p1_ff;
  logic        p0_wrapped, p0_next_wrapped;
  logic [ACPU_ROW_W-1:0] p0_scroll_phys;
  logic [ROW_W-1:0] p1_scroll_phys;
  logic [ACPU_ROW_W-1:0] rnd_view0;
  /* verilator lint_on UNDRIVEN */
  /* verilator lint_on UNUSEDSIGNAL */

  logic        init_busy, page_ready;
  logic [PAGE_ADDR_W-1:0] init_idx;

  // Compact single-page storage: {generation[7:0], char[7:0]}.
  /* verilator lint_off UNUSEDSIGNAL */
  /* verilator lint_off UNDRIVEN */
  logic [15:0] c_page_mem [0:CPAGE_CELLS-1];
  logic [15:0] c_q;
  logic [CPAGE_ADDR_W-1:0] c_raddr, c_waddr;
  logic [15:0] c_wdata;
  logic        c_we;
  logic [ROW_W-1:0]  c_top, c_row;
  logic [COL_W-1:0]  c_col;
  logic [8*CPAGE_ROWS-1:0] c_phys_gen;
  logic [ROW_W-1:0]  c_next_top, c_next_row;
  logic [COL_W-1:0]  c_next_col;
  logic        c_scroll, c_ff, c_clear;
  logic        c_wrapped, c_next_wrapped;
  logic [ROW_W-1:0]  c_scroll_phys;
  logic [1:0]  c_text_page;
  /* verilator lint_on UNUSEDSIGNAL */

  // ── framebuffer renderer ─────────────────────────────────────────────
  logic        rnd_active, rnd_active_d;
  logic [ROW_W-1:0] rnd_row, rnd_row_d;
  logic [COL_W-1:0] rnd_col, rnd_col_d;
  logic [FB_ADDR_W-1:0] rnd_idx, rnd_idx_d;
  logic [1:0]  rnd_page;
  logic [7:0]  rnd_gen0_cur;
  /* verilator lint_off UNUSEDSIGNAL */
  logic [7:0]  rnd_gen1_cur;  // compact keeps this at zero
  /* verilator lint_on UNUSEDSIGNAL */
  logic        render_start;

  assign render_start = (hc == 12'd0) && (vc == 12'(V_VISIBLE)) &&
                        page_ready && !rnd_active &&
                        (!page_needs_ram || page_pre_pending);
  assign fb_we = rnd_active_d;
  assign fb_we_addr = rnd_idx_d;

  // ── time base / CPI ──────────────────────────────────────────────────
  logic [31:0] tick_div;
  logic [31:0] hz_val;
  logic        tick_now;
  // Time-of-day digits are kept in BCD so the status formatter never divides
  // by 10 on the pixel path.
  logic [3:0]  up_h10, up_h1, up_m10, up_m1, up_s10, up_s1;

  logic        div_busy;
  logic [6:0]  div_cnt;
  logic        div_phase_q;
  /* verilator lint_off UNUSEDSIGNAL */
  logic [63:0] div_num, div_den, div_q;
  logic [64:0] div_r, div_r_shift;  // wide remainder is arithmetic state
  /* verilator lint_on UNUSEDSIGNAL */
  logic [63:0] div_q_shift;
  logic        div_ge_c;
  logic [32:0] div_a_hi, div_b_hi;
  logic [31:0] div_a_lo, div_b_lo;
  logic        div_ge_hi, div_eq_hi, div_ge_lo;
  logic [32:0] div_sub_lo;
  logic        div_borrow;
  logic [31:0] div_diff_lo;
  // Two-cycle divider iteration: 32-bit low compare/subtract in phase 0 and
  // the registered high half/carry in phase 1.  This removes the 65-bit
  // compare+subtract from the 25 MHz path.
  logic [32:0] div_a_hi_q, div_b_hi_q;
  logic        div_ge_hi_q, div_eq_hi_q, div_ge_lo_q;
  logic        div_borrow_q;
  logic [31:0] div_diff_lo_q;
  logic [32:0] div_diff_hi_c;
  logic [15:0] cpi_value;

  assign hz_val = (clk_hz_i == 32'd0) ? 32'(CLK_HZ) : clk_hz_i;
  assign tick_now = (tick_div >= (hz_val - 32'd1));
  assign div_r_shift = {div_r[63:0], div_num[63]};
  assign div_a_hi = div_r_shift[64:32];
  assign div_a_lo = div_r_shift[31:0];
  assign div_b_hi = {1'b0, div_den[63:32]};
  assign div_b_lo = div_den[31:0];
  assign div_ge_hi = (div_a_hi > div_b_hi);
  assign div_eq_hi = (div_a_hi == div_b_hi);
  assign div_ge_lo = (div_a_lo >= div_b_lo);
  assign div_sub_lo = {1'b0, div_a_lo} - {1'b0, div_b_lo};
  assign div_borrow = div_sub_lo[32];
  assign div_diff_lo = div_sub_lo[31:0];
  assign div_ge_c = div_ge_hi_q || (div_eq_hi_q && div_ge_lo_q);
  assign div_diff_hi_c = div_a_hi_q - div_b_hi_q - {32'd0, div_borrow_q};
  assign div_q_shift = {div_q[62:0], div_ge_c};

  // ── helper functions ─────────────────────────────────────────────────
  `include "video/besm6_video_number_functions.svh"

  `include "video/besm6_video_row_functions.svh"

  assign c_clear = ((page_sel_i == 2'd0) || (page_sel_i == 2'd1)) &&
                   (page_sel_i != c_text_page);

  // GOST -> printable ASCII transliteration for the bitmap font.  The mixed
  // BESM-6/GOST alphabet uses Latin homoglyphs where they exist and simple
  // Latin transliterations otherwise.  This is deliberately a display
  // convenience, not a text encoding conversion.
  `include "video/besm6_video_text_functions.svh"

  // ── MENU page helpers ────────────────────────────────────────────────
  // Packed constants keep the menu text synthesesizable by Yosys too (it
  // does not accept SystemVerilog `string` arguments).
  localparam logic [8*80-1:0] TXT_TITLE =
      "BESM-6  SD/FAT  select image";
  localparam logic [8*80-1:0] TXT_FOOTER =
      "UP/DOWN select   PGUP/PGDN page   ENTER load   R rescan   ESC cancel";
  localparam logic [8*80-1:0] TXT_KEYS =
      "F1/F2/F3 shortcuts   HOME/END first/last";
  // Six-byte state strings for the 6-character status field.  The old
  // 80-byte constants made menu_state_char an 80:1 byte mux per state even
  // though only the first six columns are ever addressed.
  localparam logic [47:0] TXT_IDLE6   = "IDLE  ";
  localparam logic [47:0] TXT_SCAN6   = "SCAN  ";
  localparam logic [47:0] TXT_MENU6   = "MENU  ";
  localparam logic [47:0] TXT_CALC6   = "CALC  ";
  localparam logic [47:0] TXT_LOAD6   = "LOAD  ";
  localparam logic [47:0] TXT_DONE6   = "DONE  ";
  localparam logic [47:0] TXT_ERROR6  = "ERROR ";
  localparam logic [47:0] TXT_CANCEL6 = "CANCEL";

  // Index a right-justified packed string constant.
  `include "video/besm6_video_menu_text_functions.svh"

  `include "video/besm6_video_menu_functions.svh"

  // ── status line characters ───────────────────────────────────────────
  // Same grouped-octal layout as oct_field_char, but the 22 digits come from
  // the precomputed arrays: no 64-bit variable shift in the per-cell path.
  `include "video/besm6_video_status_functions.svh"

  // ── debug page characters ────────────────────────────────────────────
  // The wide (128-column) page has room for one register per line, which is
  // the historical monitor/dialog layout: A, Y, R, C, K, H, then M0..M15,
  // a separator, and the auxiliary state.  Register numbers are DECIMAL; only
  // values are octal.  The 80-column geometry has only 28 text rows for 36
  // lines, so it uses a documented second column: main registers stay
  // one-per-line in the left column, auxiliary state moves to the right.
  // Values are still one register per line.
  localparam logic [8*80-1:0] TXT_DBG_TITLE = "BESM-6 DEBUG";
  localparam logic [8*80-1:0] TXT_DBG_AUX   = "AUXILIARY";
  localparam logic [8*80-1:0] TXT_DBG_RLEG  =
      "R bits 6..1: NORM ROUND LOG MUL ADD OVFL";
  localparam logic [8*80-1:0] TXT_DBG_CLEG  =
      "C = 15-bit change register; ACT = apply flag";
  localparam logic [8*80-1:0] TXT_DBG_CLEG80 = "C 15-bit; ACT=apply";
  localparam logic [8*80-1:0] TXT_DBG_M0LEG =
      "M0 = 0 (CONSTANT ZERO, NOT AN INDEX)";
  localparam logic [8*80-1:0] TXT_DBG_HLEG  =
      "H = half-word selector";
  localparam logic [8*80-1:0] TXT_DBG_SEP   =
      "----------- AUXILIARY -----------";

  `include "video/besm6_video_debug_functions.svh"

  // ── memory-dump page characters (logical rows 0..27) ─────────────────
  // Three 48-bit words per row (address + 3 x 21-character grouped-octal
  // words).  The integration commits a 48-word window (16 rows x 3 words);
  // `word` is the word selected by dump_idx_o for this cell, and `base` is the
  // word address of the first word in the window.
  `include "video/besm6_video_mem_functions.svh"

  // Format engine source: this is the only consumer of debug_char/mem_char/
  // menu_char in the frame path.  It runs during vblank (2 clocks per cell),
  // not in the pixel scan.
  `include "video/besm6_video_palette_functions.svh"

  // ── timing / pixel pipeline ──────────────────────────────────────────
  logic [7:0]  glyph_bits;
  logic        pixel_on;
  logic [23:0] rgb_next, rgb_q;

  // hc/CELL_W and vc/CELL_H are the character coordinates; hc%CELL_W and
  // vc%CELL_H (registered into hc_d1/vc_d1) are the pixel offset inside the
  // glyph cell.  For the 80x30 mode these reduce to the original /8 and /16
  // shifts.  WIDE128 uses the registered cell/pixel counters above so the
  // pixel path contains no /5 or /10 divider.
  assign fb_rd_addr = de_now
    ? (WIDE128
       ? FB_ADDR_W'((vc_cell_q * FB_COLS) + hc_cell_q)
       : FB_ADDR_W'((vc[8:4] * 12'd80) + hc[9:3]))
    : {FB_ADDR_W{1'b0}};

  `include "video/besm6_video_font_generate.svh"

  // Word index for the memory-dump window.  It is driven during the render
  // address cycle (rnd_row/rnd_col); the integration's registered RAM supplies
  // the matching word in the following data cycle.
  always_comb begin
    int wc;
    int ci;
    dump_idx_o = 7'd0;
    // The title and column header occupy logical rows 0 and 1, so data rows
    // start at framebuffer row 2*TEXT_TOP.  dump_idx_o is the word index for
    // the cell in the *next* data cycle, exactly like the page-ring read.
    // Word select is a small compare tree, not a division by MEM_WORD_STRIDE.
    if (page_pre_busy && (page_sel_i == 2'd2) && mem_view_i &&
        (page_pre_row >= ROW_W'(2 * TEXT_TOP)) &&
        (page_pre_row < ROW_W'(2 * TEXT_TOP + MEM_ROWS)) &&
        (page_pre_col >= COL_W'(MEM_WORD0)) &&
        (page_pre_col < COL_W'(MEM_WORD0 + MEM_WPR * MEM_WORD_STRIDE))) begin
      wc = 0;
      for (ci = 0; ci < MEM_WPR; ci = ci + 1)
        if (int'(page_pre_col) >= (MEM_WORD0 + ci * MEM_WORD_STRIDE))
          wc = ci;
      dump_idx_o = 7'((page_pre_row - ROW_W'(2 * TEXT_TOP)) * MEM_WPR + wc);
    end else if (rnd_active && (rnd_page == 2'd2) && mem_view_i &&
        (rnd_row >= ROW_W'(2 * TEXT_TOP)) &&
        (rnd_row < ROW_W'(2 * TEXT_TOP + MEM_ROWS)) &&
        (rnd_col >= COL_W'(MEM_WORD0)) &&
        (rnd_col < COL_W'(MEM_WORD0 + MEM_WPR * MEM_WORD_STRIDE))) begin
      wc = 0;
      for (ci = 0; ci < MEM_WPR; ci = ci + 1)
        if (int'(rnd_col) >= (MEM_WORD0 + ci * MEM_WORD_STRIDE))
          wc = ci;
      dump_idx_o = 7'((rnd_row - ROW_W'(2 * TEXT_TOP)) * MEM_WPR + wc);
    end
  end

  always_comb begin
    pixel_on = glyph_bits[CELL_W - 1 - hc_d1];
    if (!fb_valid || !de_d1)
      rgb_next = 24'h000000;
    else if (fb_q[15])                       // status bar
      rgb_next = pixel_on ? 24'hFFFFFF : RGB_STATUS_BG;
    else if (fb_q[14])                       // reverse-video cursor
      rgb_next = pixel_on ? 24'h000000 : palette(fb_q[9:8]);
    else
      rgb_next = pixel_on ? palette(fb_q[9:8]) : 24'h000000;
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      hc <= 12'd0;
      vc <= 12'd0;
      hc_d1 <= 3'd0;
      vc_d1 <= 4'd0;
      hs_d1 <= 1'b1; hs_d2 <= 1'b1;
      vs_d1 <= 1'b1; vs_d2 <= 1'b1;
      de_d1 <= 1'b0; de_d2 <= 1'b0;
      rgb_q <= 24'h000000;
    end else begin
      if (hc == 12'(H_TOTAL - 1)) begin
        hc <= 12'd0;
        if (vc == 12'(V_TOTAL - 1))
          vc <= 12'd0;
        else
          vc <= vc + 12'd1;
      end else begin
        hc <= hc + 12'd1;
      end
      hc_d1 <= WIDE128 ? hc_pix_q : hc[2:0];
      vc_d1 <= WIDE128 ? vc_pix_q : vc[3:0];
      hs_d1 <= hs_now; hs_d2 <= hs_d1;
      vs_d1 <= vs_now; vs_d2 <= vs_d1;
      de_d1 <= de_now; de_d2 <= de_d1;
      rgb_q <= rgb_next;
    end
  end

  assign pclk  = clk;
  assign hsync = hs_d2;
  assign vsync = vs_d2;
  assign de    = de_d2;
  assign rgb   = rgb_q;

  // ── framebuffer storage (inferred block RAM) ─────────────────────────
  // No asynchronous reset and no reset of the array contents: the renderer
  // fills every cell during the first vertical blanking interval.
  always_ff @(posedge clk) begin
    if (rst) begin
      fb_q <= 16'h0000;
      fb_valid <= 1'b0;
    end else begin
      if (fb_page_switch)
        fb_valid <= 1'b0;
      if (fb_we)
        fb[fb_we_addr] <= fb_store(fb_wdata);
      fb_q <= fb_load(fb[fb_rd_addr]);
      // A page/MENU switch invalidates the scan until the next full render
      // pass has rewritten every framebuffer cell.
      if (rnd_active_d && (rnd_idx_d == FB_ADDR_W'(FB_CELLS - 1)))
        fb_valid <= 1'b1;
    end
  end

  // ── initialization counter (both storage modes) ──────────────────────
  always_ff @(posedge clk) begin
    if (rst) begin
      init_busy <= 1'b1;
      init_idx <= {PAGE_ADDR_W{1'b0}};
      page_ready <= 1'b0;
    end else if (init_busy) begin
      if (init_idx == PAGE_ADDR_W'(INIT_CELLS - 1)) begin
        init_busy <= 1'b0;
        page_ready <= 1'b1;
      end else begin
        init_idx <= init_idx + 1'b1;
      end
    end
  end

  // ── text storage (inferred block RAM) ────────────────────────────────
  `include "video/besm6_video_storage_generate.svh"

  // ── renderer source selection ────────────────────────────────────────
  logic [ROW_W-1:0] rnd_lrow;
  always_comb begin
    rnd_lrow = {ROW_W{1'b0}};
    if (rnd_active && (rnd_row >= ROW_W'(TEXT_TOP)))
      rnd_lrow = rnd_row - ROW_W'(TEXT_TOP);
  end

  `include "video/besm6_video_render_src.svh"

  assign status_we    = !rnd_active && oct_ready_q;
  assign status_re    = rnd_active;
  assign status_waddr = status_pre_row ? STATUS_AW'(STATUS_COLS) +
                                          STATUS_AW'(status_pre_col)
                                       : STATUS_AW'(status_pre_col);
  assign status_wdata = {ATTR_BAR, status_char(status_pre_row, status_pre_col)};
  assign status_raddr = STATUS_AW'(rnd_row[0] ? STATUS_COLS : 0) +
                        STATUS_AW'(rnd_col);

  always_ff @(posedge clk) begin
    if (rst) begin
      status_pre_col  <= 8'd0;
      status_pre_row  <= 1'b0;
    end else if (status_we) begin
      if (status_pre_col == 8'(STATUS_COLS - 1)) begin
        status_pre_col <= 8'd0;
        status_pre_row <= ~status_pre_row;
      end else begin
        status_pre_col <= status_pre_col + 8'd1;
      end
    end
  end

  // ── DEBUG/MENU format engine ─────────────────────────────────────────
  // The page-selected formatter runs only while the framebuffer renderer is
  // idle, at two clocks per cell.  A completed pass sets page_pre_pending; the
  // vblank render may start only when that snapshot is ready.  On the real
  // timing the pass starts late in active video and completes before vblank.
  logic page_pre_start;
  assign page_needs_ram = (page_sel_i == 2'd2) || (page_sel_i == 2'd3);
  assign page_pre_start = page_ready && !rnd_active && !page_pre_busy &&
                          !page_pre_pending && page_needs_ram;
  assign page_we    = page_pre_busy && (page_pre_phase == 2'd2);
  assign page_waddr = PAGE_RAM_AW'(page_pre_row * PAGE_RAM_AW'(FB_COLS) +
                                   PAGE_RAM_AW'(page_pre_col));
  assign page_wdata = page_pre_data;
  assign page_re    = rnd_active &&
                      ((rnd_page == 2'd2) || (rnd_page == 2'd3));
  assign page_raddr = PAGE_RAM_AW'(rnd_row * PAGE_RAM_AW'(FB_COLS) +
                                   PAGE_RAM_AW'(rnd_col));

  always_ff @(posedge clk) begin
    if (rst) begin
      page_pre_busy    <= 1'b0;
      page_pre_phase   <= 2'd0;
      page_pre_row     <= ROW_W'(TEXT_TOP);
      page_pre_col     <= {COL_W{1'b0}};
      page_pre_pending <= 1'b0;
      page_pre_kind_q  <= 2'd0;
      page_pre_base_q  <= 17'd0;
    end else if (fb_page_switch) begin
      page_pre_busy    <= 1'b0;
      page_pre_phase   <= 2'd0;
      page_pre_row     <= ROW_W'(TEXT_TOP);
      page_pre_col     <= {COL_W{1'b0}};
      page_pre_pending <= 1'b0;
    end else if (render_start && page_needs_ram) begin
      // Snapshot consumed by this vblank render; next frame formats again.
      page_pre_pending <= 1'b0;
    end else if (page_pre_pending &&
                 (page_pre_kind_q != {page_sel_i[0], mem_view_i})) begin
      page_pre_pending <= 1'b0;
    end else if (page_pre_pending && (page_sel_i == 2'd2) && mem_view_i &&
                 (page_pre_base_q != dump_base_i)) begin
      page_pre_pending <= 1'b0;
    end else if (page_pre_start) begin
      page_pre_busy    <= 1'b1;
      page_pre_phase   <= 2'd0;
      page_pre_row     <= ROW_W'(TEXT_TOP);
      page_pre_col     <= {COL_W{1'b0}};
      page_pre_pending <= 1'b0;
      page_pre_kind_q  <= {page_sel_i[0], mem_view_i};
      page_pre_base_q  <= dump_base_i;
    end else if (page_pre_busy) begin
      if ((page_pre_kind_q != {page_sel_i[0], mem_view_i}) ||
          ((page_sel_i == 2'd2) && mem_view_i &&
           (page_pre_base_q != dump_base_i))) begin
        // A page/sub-view/base change mid-fill would mix two snapshots.
        page_pre_busy    <= 1'b0;
        page_pre_phase   <= 2'd0;
        page_pre_pending <= 1'b0;
        page_pre_row     <= ROW_W'(TEXT_TOP);
        page_pre_col     <= {COL_W{1'b0}};
      end else if (page_pre_phase == 2'd0) begin
        page_pre_phase <= 2'd1;
      end else if (page_pre_phase == 2'd1) begin
        // Capture the formatter output after the dump-RAM address pipeline
        // has had one cycle to return the matching word.
        page_pre_data  <= page_pre_cell(page_pre_row, page_pre_col);
        page_pre_phase <= 2'd2;
      end else begin
        page_pre_phase <= 2'd0;
        if (page_pre_col == COL_W'(FB_COLS - 1)) begin
          page_pre_col <= {COL_W{1'b0}};
          if (page_pre_row == ROW_W'(FB_ROWS - 1)) begin
            page_pre_busy    <= 1'b0;
            page_pre_pending <= 1'b1;
            page_pre_row     <= ROW_W'(TEXT_TOP);
          end else begin
            page_pre_row <= page_pre_row + ROW_W'(1);
          end
        end else begin
          page_pre_col <= page_pre_col + COL_W'(1);
        end
      end
    end
  end

  // ── framebuffer renderer ─────────────────────────────────────────────
  always_ff @(posedge clk) begin
    if (rst) begin
      rnd_active <= 1'b0;
      rnd_active_d <= 1'b0;
      rnd_row <= {ROW_W{1'b0}};
      rnd_col <= {COL_W{1'b0}};
      rnd_idx <= {FB_ADDR_W{1'b0}};
      rnd_row_d <= {ROW_W{1'b0}};
      rnd_col_d <= {COL_W{1'b0}};
      rnd_idx_d <= {FB_ADDR_W{1'b0}};
      rnd_page <= 2'd0;
      rnd_view0 <= {ACPU_ROW_W{1'b0}};
    end else if (fb_page_switch) begin
      // Abort an in-flight render; fb_valid was cleared on the switch and
      // the next full render rewrites every cell before the scan is enabled.
      rnd_active <= 1'b0;
      rnd_active_d <= 1'b0;
    end else if (render_start) begin
      rnd_active <= 1'b1;
      rnd_active_d <= 1'b0;
      rnd_row <= {ROW_W{1'b0}};
      rnd_view0 <= p0_view;
      rnd_col <= {COL_W{1'b0}};
      rnd_idx <= {FB_ADDR_W{1'b0}};
      rnd_row_d <= {ROW_W{1'b0}};
      rnd_col_d <= {COL_W{1'b0}};
      rnd_idx_d <= {FB_ADDR_W{1'b0}};
      rnd_page <= page_sel_i;
    end else if (rnd_active) begin
      rnd_active_d <= 1'b1;
      rnd_row_d <= rnd_row;
      rnd_col_d <= rnd_col;
      rnd_idx_d <= rnd_idx;

      if (rnd_col == COL_W'(FB_COLS - 1)) begin
        rnd_col <= {COL_W{1'b0}};
        if (rnd_row == ROW_W'(FB_ROWS - 1))
          rnd_active <= 1'b0;
        else
          rnd_row <= rnd_row + ROW_W'(1);
      end else begin
        rnd_col <= rnd_col + COL_W'(1);
      end
      rnd_idx <= rnd_idx + 1'b1;
    end else begin
      rnd_active_d <= 1'b0;
    end
  end

  // ── time base and average CPI ────────────────────────────────────────
  always_ff @(posedge clk) begin
    if (rst) begin
      tick_div <= 32'd0;
      up_h10 <= 4'd0;
      up_h1  <= 4'd0;
      up_m10 <= 4'd0;
      up_m1  <= 4'd0;
      up_s10 <= 4'd0;
      up_s1  <= 4'd0;
    end else if (tick_now) begin
      tick_div <= 32'd0;
      // 10 Hz BCD clock.  Digits are stored directly so the status row can
      // select them without any /10 or %10.
      if (up_s1 == 4'd9) begin
        up_s1 <= 4'd0;
        if (up_s10 == 4'd5) begin
          up_s10 <= 4'd0;
          if (up_m1 == 4'd9) begin
            up_m1 <= 4'd0;
            if (up_m10 == 4'd5) begin
              up_m10 <= 4'd0;
              if ((up_h10 == 4'd2) && (up_h1 == 4'd3)) begin
                up_h10 <= 4'd0;
                up_h1  <= 4'd0;
              end else if (up_h1 == 4'd9) begin
                up_h1  <= 4'd0;
                up_h10 <= up_h10 + 4'd1;
              end else begin
                up_h1 <= up_h1 + 4'd1;
              end
            end else begin
              up_m10 <= up_m10 + 4'd1;
            end
          end else begin
            up_m1 <= up_m1 + 4'd1;
          end
        end else begin
          up_s10 <= up_s10 + 4'd1;
        end
      end else begin
        up_s1 <= up_s1 + 4'd1;
      end
    end else begin
      tick_div <= tick_div + 32'd1;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      div_busy <= 1'b0;
      div_cnt <= 7'd0;
      div_phase_q <= 1'b0;
      div_num <= 64'd0;
      div_den <= 64'd1;
      div_q <= 64'd0;
      div_r <= 65'd0;
      div_ge_hi_q <= 1'b0;
      div_eq_hi_q <= 1'b0;
      div_ge_lo_q <= 1'b0;
      div_borrow_q <= 1'b0;
      div_a_hi_q <= 33'd0;
      div_b_hi_q <= 33'd0;
      div_diff_lo_q <= 32'd0;
      cpi_value <= 16'd0;
    end else if (tick_now && !div_busy) begin
      if (retired_i == 64'd0) begin
        cpi_value <= 16'd0;
        div_busy <= 1'b0;
        div_phase_q <= 1'b0;
      end else begin
        div_num <= cycles_i;
        div_den <= retired_i;
        div_q <= 64'd0;
        div_r <= 65'd0;
        div_cnt <= 7'd64;
        div_phase_q <= 1'b0;
        div_busy <= 1'b1;
      end
    end else if (div_busy) begin
      if (!div_phase_q) begin
        // Phase 0: 32-bit low compare/subtract and high-half compare.
        div_a_hi_q  <= div_a_hi;
        div_b_hi_q  <= div_b_hi;
        div_ge_hi_q <= div_ge_hi;
        div_eq_hi_q <= div_eq_hi;
        div_ge_lo_q <= div_ge_lo;
        div_borrow_q <= div_borrow;
        div_diff_lo_q <= div_diff_lo;
        div_phase_q <= 1'b1;
      end else begin
        // Phase 1: commit the bit iteration and shift the dividend.
        div_r <= div_ge_c ? {div_diff_hi_c, div_diff_lo_q}
                          : {div_a_hi_q, div_a_lo};
        div_q <= div_q_shift;
        div_num <= {div_num[62:0], 1'b0};
        div_cnt <= div_cnt - 7'd1;
        div_phase_q <= 1'b0;
        if (div_cnt == 7'd1) begin
          cpi_value <= (div_q_shift[63:16] != 48'd0) ? 16'hFFFF
                                                      : div_q_shift[15:0];
          div_busy <= 1'b0;
        end
      end
    end
  end

  `include "video/besm6_video_write_generate.svh"

endmodule

`endif  // BESM6_VIDEO_TEXT_SV
