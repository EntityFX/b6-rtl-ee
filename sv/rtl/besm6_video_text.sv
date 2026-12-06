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

  generate
    if (WIDE128) begin : g_wide_cell_counters
      always_ff @(posedge clk) begin
        if (rst) begin
          hc_cell_q <= '0;
          hc_pix_q  <= '0;
          vc_cell_q <= '0;
          vc_pix_q  <= '0;
        end else begin
          if (hc == 12'(H_TOTAL - 1)) begin
            hc_cell_q <= '0;
            hc_pix_q  <= '0;
          end else if (hc_pix_q == 3'(CELL_W - 1)) begin
            hc_pix_q  <= '0;
            hc_cell_q <= hc_cell_q + 1'b1;
          end else begin
            hc_pix_q <= hc_pix_q + 1'b1;
          end

          // vc advances on the hc wrap, so update its counters on that edge.
          if (hc == 12'(H_TOTAL - 1)) begin
            if (vc == 12'(V_TOTAL - 1)) begin
              vc_cell_q <= '0;
              vc_pix_q  <= '0;
            end else if (vc_pix_q == 4'(CELL_H - 1)) begin
              vc_pix_q  <= '0;
              vc_cell_q <= vc_cell_q + 1'b1;
            end else begin
              vc_pix_q <= vc_pix_q + 1'b1;
            end
          end
        end
      end
    end
  endgenerate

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
  function automatic logic [FB_STORE_W-1:0] fb_store(input logic [15:0] w);
    fb_store = {w[15], w[14], w[9:8], w[7:0]};
  endfunction
  function automatic logic [15:0] fb_load(input logic [FB_STORE_W-1:0] s);
    fb_load = {s[11], s[10], 4'b0, s[9:8], s[7:0]};
  endfunction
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
  function automatic logic [PG_STORE_W-1:0] pg_store(input logic [23:0] w);
    pg_store = {w[23:16], w[9:8], w[7:0]};
  endfunction
  function automatic logic [23:0] pg_load(input logic [PG_STORE_W-1:0] s);
    pg_load = {s[17:10], 6'b0, s[9:8], s[7:0]};
  endfunction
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
  function automatic logic [7:0] hex_digit(input logic [3:0] v);
    hex_digit = (v < 4'd10) ? (8'h30 + {4'd0, v}) : (8'h41 + {4'd0, v} - 8'd10);
  endfunction

  function automatic logic [7:0] dec_digit(input logic [7:0] v);
    dec_digit = 8'h30 + (v % 8'd10);
  endfunction

  // Decimal digit for a 0..15 value: no divider, just one compare/subtract.
  function automatic logic [7:0] dec_digit4(input logic [3:0] v);
    dec_digit4 = 8'h30 + ((v >= 4'd10) ? (v - 4'd10) : {4'd0, v});
  endfunction

  // ── grouped octal formatting (BESM-6 monitor convention) ─────────────
  // A field of `digits` octal digits is grouped in threes from the right; the
  // leftmost group may be one or two digits.  Group separators are single
  // spaces.  Examples:
  //   48-bit: 0 000 000 000 000 000   (16 digits / 21 chars)
  //   64-bit: 0 000 000 000 000 000 000 000 (22 digits / 29 chars)
  //   15-bit: 00 000                  (5 digits / 6 chars)
  //    6-bit: 00                      (2 digits / 2 chars)
  function automatic logic [7:0] oct_digit(input logic [2:0] v);
    oct_digit = 8'h30 + {5'd0, v};
  endfunction

  function automatic logic [7:0] oct_digit_at(input logic [63:0] v,
                                               input int digits,
                                               input int n);
    oct_digit_at = oct_digit(3'((v >> (3 * (digits - 1 - n))) & 64'h7));
  endfunction

  function automatic logic [7:0] oct_field_char(input logic [63:0] v,
                                                 input int digits,
                                                 input int start,
                                                 input logic [6:0] col);
    automatic int off, loc, lead, n;
    off = int'(col) - start;
    if (off < 0)
      oct_field_char = SPACE;
    else begin
      lead = digits % 3;
      if (lead == 0)
        lead = 3;
      if (off < lead)
        oct_field_char = oct_digit_at(v, digits, off);
      else begin
        loc = off - lead;
        if ((loc % 4) == 0)
          oct_field_char = SPACE;
        else begin
          n = lead + (loc / 4) * 3 + (loc % 4) - 1;
          if (n >= digits)
            oct_field_char = SPACE;
          else
            oct_field_char = oct_digit_at(v, digits, n);
        end
      end
    end
  endfunction

  // Memory addresses: exactly the view's octal digit count (5 for a 15-bit
  // main memory, 6 for 16/17-bit, 7 for 21-bit media), no group separators.
  function automatic logic [7:0] oct_addr_char(input logic [20:0] addr,
                                                input int digits,
                                                input int start,
                                                input logic [6:0] col);
    automatic int off;
    off = int'(col) - start;
    if ((off < 0) || (off >= digits))
      oct_addr_char = SPACE;
    else
      oct_addr_char = oct_digit_at({43'd0, addr}, digits, off);
  endfunction

  // Hex digit `col - start` of `digits` MSB-first digits.
  function automatic logic [7:0] hex_at(input logic [63:0] v,
                                        input int start,
                                        input int digits,
                                        input logic [6:0] col);
    automatic int idx;
    idx = int'(col) - start;
    if (idx < 0 || idx >= digits)
      hex_at = SPACE;
    else
      hex_at = hex_digit(v[4 * (digits - 1 - idx) +: 4]);
  endfunction

  function automatic logic [ROW_W-1:0] next_top(input logic [ROW_W-1:0] t);
    next_top = (t == ROW_W'(PAGE_ROWS - 1)) ? {ROW_W{1'b0}} : (t + ROW_W'(1));
  endfunction

  function automatic logic [ROW_W-1:0] phys_row(input logic [ROW_W-1:0] t,
                                                input logic [ROW_W-1:0] logical_row);
    automatic logic [ROW_SUM_W-1:0] s;
    s = {1'b0, t} + {1'b0, logical_row};
    if (s >= ROW_SUM_W'(PAGE_ROWS))
      s = s - ROW_SUM_W'(PAGE_ROWS);
    phys_row = s[ROW_W-1:0];
  endfunction

  function automatic logic [PAGE_ADDR_W-1:0] page_addr(input logic [ROW_W-1:0] t,
                                                       input logic [ROW_W-1:0] logical_row,
                                                       input logic [COL_W-1:0] col);
    page_addr = PAGE_ADDR_W'(phys_row(t, logical_row) * PAGE_COLS + col);
  endfunction

  // ACPU history ring helpers.  `top0` is the oldest row of the newest
  // window; `view` moves the displayed window back through retained history.
  function automatic logic [ACPU_ROW_W-1:0] acpu_next_top(
      input logic [ACPU_ROW_W-1:0] t);
    acpu_next_top = (t == ACPU_ROW_W'(ACPU_ROWS - 1))
                    ? {ACPU_ROW_W{1'b0}} : (t + ACPU_ROW_W'(1));
  endfunction

  function automatic logic [ACPU_ROW_W-1:0] acpu_row_add(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ROW_W:0] d);
    automatic logic [ACPU_ROW_W:0] s;
    s = {1'b0, t} + {1'b0, d};
    if (s >= (ACPU_ROW_W+1)'(ACPU_ROWS))
      s = s - (ACPU_ROW_W+1)'(ACPU_ROWS);
    acpu_row_add = s[ACPU_ROW_W-1:0];
  endfunction

  function automatic logic [ACPU_ROW_W-1:0] acpu_view_top(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ACPU_ROW_W-1:0] view);
    automatic logic [ACPU_ROW_W:0] s;
    if (t >= view)
      s = {1'b0, t} - {1'b0, view};
    else
      s = {1'b0, t} + (ACPU_ROW_W+1)'(ACPU_ROWS) - {1'b0, view};
    acpu_view_top = s[ACPU_ROW_W-1:0];
  endfunction

  function automatic logic [ACPU_ROW_W-1:0] acpu_phys_row(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ACPU_ROW_W-1:0] view,
      input logic [ROW_W-1:0] logical_row);
    acpu_phys_row = acpu_row_add(acpu_view_top(t, view),
                                 {1'b0, logical_row});
  endfunction

  function automatic logic [ACPU_ADDR_W-1:0] acpu_addr(
      input logic [ACPU_ROW_W-1:0] t,
      input logic [ACPU_ROW_W-1:0] view,
      input logic [ROW_W-1:0] logical_row,
      input logic [COL_W-1:0] col);
    acpu_addr = ACPU_ADDR_W'(acpu_phys_row(t, view, logical_row) *
                             PAGE_COLS + col);
  endfunction

  function automatic logic [ROW_W-1:0] cphys_row(input logic [ROW_W-1:0] t,
                                                 input logic [ROW_W-1:0] logical_row);
    automatic logic [ROW_SUM_W-1:0] s;
    s = {1'b0, t} + {1'b0, logical_row};
    if (s >= ROW_SUM_W'(CPAGE_ROWS))
      s = s - ROW_SUM_W'(CPAGE_ROWS);
    cphys_row = s[ROW_W-1:0];
  endfunction

  function automatic logic [CPAGE_ADDR_W-1:0] cpage_addr(input logic [ROW_W-1:0] t,
                                                         input logic [ROW_W-1:0] logical_row,
                                                         input logic [COL_W-1:0] col);
    cpage_addr = CPAGE_ADDR_W'(cphys_row(t, logical_row) * CPAGE_COLS + col);
  endfunction

  function automatic logic [ROW_W-1:0] cnext_top(input logic [ROW_W-1:0] t);
    cnext_top = (t == ROW_W'(CPAGE_ROWS - 1)) ? {ROW_W{1'b0}} : (t + ROW_W'(1));
  endfunction

  assign c_clear = ((page_sel_i == 2'd0) || (page_sel_i == 2'd1)) &&
                   (page_sel_i != c_text_page);

  // GOST -> printable ASCII transliteration for the bitmap font.  The mixed
  // BESM-6/GOST alphabet uses Latin homoglyphs where they exist and simple
  // Latin transliterations otherwise.  This is deliberately a display
  // convenience, not a text encoding conversion.
  function automatic logic [7:0] gost_to_ascii(input logic [7:0] c);
    case (c)
      8'h00: gost_to_ascii = "0";
      8'h01: gost_to_ascii = "1";
      8'h02: gost_to_ascii = "2";
      8'h03: gost_to_ascii = "3";
      8'h04: gost_to_ascii = "4";
      8'h05: gost_to_ascii = "5";
      8'h06: gost_to_ascii = "6";
      8'h07: gost_to_ascii = "7";
      8'h08: gost_to_ascii = "8";
      8'h09: gost_to_ascii = "9";
      8'h0A: gost_to_ascii = "+";
      8'h0B: gost_to_ascii = "-";
      8'h0C: gost_to_ascii = "/";
      8'h0D: gost_to_ascii = ",";
      8'h0E: gost_to_ascii = ".";
      8'h0F: gost_to_ascii = " ";
      8'h12: gost_to_ascii = "(";
      8'h13: gost_to_ascii = ")";
      8'h15: gost_to_ascii = "=";
      8'h16: gost_to_ascii = ";";
      8'h17: gost_to_ascii = "[";
      8'h18: gost_to_ascii = "]";
      8'h19: gost_to_ascii = "*";
      8'h1B: gost_to_ascii = "'";
      8'h1C: gost_to_ascii = "?";
      8'h1D: gost_to_ascii = "<";
      8'h1E: gost_to_ascii = ">";
      8'h1F: gost_to_ascii = ":";
      8'h20: gost_to_ascii = "A";
      8'h21: gost_to_ascii = "B";
      8'h22: gost_to_ascii = "V";
      8'h23: gost_to_ascii = "G";
      8'h24: gost_to_ascii = "D";
      8'h25: gost_to_ascii = "E";
      8'h26: gost_to_ascii = "Z";
      8'h27: gost_to_ascii = "Z";
      8'h28: gost_to_ascii = "I";
      8'h29: gost_to_ascii = "J";
      8'h2A: gost_to_ascii = "K";
      8'h2B: gost_to_ascii = "L";
      8'h2C: gost_to_ascii = "M";
      8'h2D: gost_to_ascii = "N";
      8'h2E: gost_to_ascii = "O";
      8'h2F: gost_to_ascii = "P";
      8'h30: gost_to_ascii = "R";
      8'h31: gost_to_ascii = "S";
      8'h32: gost_to_ascii = "T";
      8'h33: gost_to_ascii = "U";
      8'h34: gost_to_ascii = "F";
      8'h35: gost_to_ascii = "X";
      8'h36: gost_to_ascii = "C";
      8'h37: gost_to_ascii = "C";
      8'h38: gost_to_ascii = "W";
      8'h39: gost_to_ascii = "W";
      8'h3A: gost_to_ascii = "Y";
      8'h3B: gost_to_ascii = "'";
      8'h3C: gost_to_ascii = "E";
      8'h3D: gost_to_ascii = "U";
      8'h3E: gost_to_ascii = "R";
      8'h3F: gost_to_ascii = "D";
      8'h40: gost_to_ascii = "F";
      8'h41: gost_to_ascii = "G";
      8'h42: gost_to_ascii = "I";
      8'h43: gost_to_ascii = "J";
      8'h44: gost_to_ascii = "L";
      8'h45: gost_to_ascii = "N";
      8'h46: gost_to_ascii = "Q";
      8'h47: gost_to_ascii = "R";
      8'h48: gost_to_ascii = "S";
      8'h49: gost_to_ascii = "U";
      8'h4A: gost_to_ascii = "V";
      8'h4B: gost_to_ascii = "W";
      8'h4C: gost_to_ascii = "Z";
      8'h57: gost_to_ascii = "?";
      8'h5B: gost_to_ascii = "!";
      8'h5C: gost_to_ascii = "\"";
      8'h5E: gost_to_ascii = "^";
      8'h5F: gost_to_ascii = "'";
      default: gost_to_ascii = SPACE;
    endcase
  endfunction

  function automatic logic [7:0] term_to_ascii(input logic [7:0] c);
    if (c >= 8'h20 && c <= 8'h7e)
      term_to_ascii = c;
    else
      term_to_ascii = SPACE;
  endfunction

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
  function automatic logic [7:0] text_at(input logic [8*80-1:0] s,
                                         input int len, input int idx);
    if ((idx >= 0) && (idx < len))
      text_at = s[(len - 1 - idx)*8 +: 8];
    else
      text_at = SPACE;
  endfunction

  function automatic logic [7:0] text6(input logic [47:0] s, input int idx);
    if ((idx >= 0) && (idx < 6))
      text6 = s[(5 - idx)*8 +: 8];
    else
      text6 = SPACE;
  endfunction

  function automatic logic [7:0] menu_state_char(input logic [2:0] st,
                                                 input int idx);
    case (st)
      3'd0: menu_state_char = text6(TXT_IDLE6, idx);
      3'd1: menu_state_char = text6(TXT_SCAN6, idx);
      3'd2: menu_state_char = text6(TXT_MENU6, idx);
      3'd3: menu_state_char = text6(TXT_CALC6, idx);
      3'd4: menu_state_char = text6(TXT_LOAD6, idx);
      3'd5: menu_state_char = text6(TXT_DONE6, idx);
      3'd6: menu_state_char = text6(TXT_ERROR6, idx);
      default: menu_state_char = text6(TXT_CANCEL6, idx);
    endcase
  endfunction

  function automatic logic [87:0] menu_slot_name(input logic [8*88-1:0] names,
                                                  input logic [2:0] slot);
    menu_slot_name = names[slot*88 +: 88];
  endfunction

  // One 8-bit decimal quotient, exact for 0..255 with a constant multiply.
  // This replaces the /10 and %10 operators the formatter used to expand.
  function automatic logic [7:0] div10_8(input logic [7:0] v);
    div10_8 = (v * 8'd205) >> 11;
  endfunction

  // Three BCD digits of a 0..255 value, computed once per call site.
  function automatic logic [11:0] bcd3(input logic [7:0] v);
    automatic logic [7:0] q10;
    begin
      q10 = div10_8(v);
      bcd3[3:0]  = (v >= 8'd200) ? 4'd2 : (v >= 8'd100) ? 4'd1 : 4'd0;
      bcd3[7:4]  = (q10 >= 8'd20) ? (q10 - 8'd20) :
                   (q10 >= 8'd10) ? (q10 - 8'd10) : q10;
      bcd3[11:8] = v - (q10 << 3) - (q10 << 1);
    end
  endfunction

  // Three-digit decimal field with leading spaces (0..255).
  function automatic logic [7:0] dec_at3(input logic [7:0] v,
                                         input int start,
                                         input logic [6:0] col);
    automatic int idx;
    automatic logic [11:0] d;
    begin
      idx = int'(col) - start;
      d = bcd3(v);
      if (idx == 0)
        dec_at3 = (v >= 8'd100) ? (8'h30 + {4'd0, d[3:0]}) : SPACE;
      else if (idx == 1)
        dec_at3 = (v >= 8'd10) ? (8'h30 + {4'd0, d[7:4]}) : SPACE;
      else if (idx == 2)
        dec_at3 = 8'h30 + {4'd0, d[11:8]};
      else
        dec_at3 = SPACE;
    end
  endfunction

  // Two-digit decimal field with a leading space (0..99).
  function automatic logic [7:0] dec_at2(input logic [7:0] v,
                                         input int start,
                                         input logic [6:0] col);
    automatic int idx;
    automatic logic [7:0] q10;
    begin
      idx = int'(col) - start;
      q10 = div10_8(v);
      if (idx == 0)
        dec_at2 = (v >= 8'd10) ? (8'h30 + q10) : SPACE;
      else if (idx == 1)
        dec_at2 = 8'h30 + (v - (q10 << 3) - (q10 << 1));
      else
        dec_at2 = SPACE;
    end
  endfunction

  // Render a raw 11-byte 8.3 FAT name as "NAME.EXT", trimming the unused
  // spaces of the 8-character base.  col is relative to the name field.
  function automatic logic [7:0] fat_name_char(input logic [87:0] nm,
                                                input logic [6:0] col);
    automatic int last;
    begin
      last = 0;
      if (nm[7:0]   != SPACE) last = 0;
      if (nm[15:8]  != SPACE) last = 1;
      if (nm[23:16] != SPACE) last = 2;
      if (nm[31:24] != SPACE) last = 3;
      if (nm[39:32] != SPACE) last = 4;
      if (nm[47:40] != SPACE) last = 5;
      if (nm[55:48] != SPACE) last = 6;
      if (nm[63:56] != SPACE) last = 7;

      if (col <= last)
        fat_name_char = nm[col*8 +: 8];
      else if (col == (last + 1))
        fat_name_char = ".";
      else if (col == (last + 2))
        fat_name_char = nm[71:64];   // ext[0]
      else if (col == (last + 3))
        fat_name_char = nm[79:72];   // ext[1]
      else if (col == (last + 4))
        fat_name_char = nm[87:80];   // ext[2]
      else
        fat_name_char = SPACE;
    end
  endfunction

  // The row port is six bits (5:0), matching the renderer's ROW_W for the
  // 128x48 geometry.  Do not narrow it to 4:0: text rows 32..45 would
  // truncate to 0..13 and repeat the top of the menu in the lower half.
  function automatic logic [7:0] menu_char(input logic [5:0] row,
                                            input logic [6:0] col);
    automatic logic [7:0] c;
    automatic logic [2:0] off;
    automatic logic [7:0] slot;
    automatic logic [7:0] page_no, total_pages;
    automatic logic [87:0] nm;
    begin
      c = SPACE;
      off = 3'd0;
      slot = 8'd0;
      page_no = (menu_page_i >> 3) + 8'd1;
      total_pages = (menu_job_count_i == 8'd0) ? 8'd1
                    : (((menu_job_count_i - 8'd1) >> 3) + 8'd1);
      nm = 88'd0;
      // WIDE128 has 48 text rows; rows 23..45 must stay blank.  Use explicit
      // six-bit literals and a guard so no case-width/synthesis quirk can
      // re-render the menu list below the footer.
      if (row <= 6'd22) begin
        case (row)
        6'd0: c = text_at(TXT_TITLE, 28, col);
        6'd2, 6'd3, 6'd4, 6'd5, 6'd6, 6'd7, 6'd8, 6'd9: begin
          off  = row - 6'd2;
          slot = menu_page_i + 8'(off);
          if (slot < menu_job_count_i) begin
            nm = menu_slot_name(menu_names_i, off);
            if (col == 7'd0)
              c = (slot == menu_selected_i) ? ">" : SPACE;
            else if ((col >= 7'd2) && (col <= 7'd14))
              c = fat_name_char(nm, col - 7'd2);
          end
        end
        6'd11: begin
          if (col == 7'd0) c = "S";
          else if (col == 7'd1) c = "T";
          else if (col == 7'd2) c = "A";
          else if (col == 7'd3) c = "T";
          else if (col == 7'd4) c = "E";
          else if ((col >= 7'd6) && (col <= 7'd11))
            c = menu_state_char(menu_state_i, col - 7'd6);
          else if (col == 7'd13) c = "F";
          else if (col == 7'd14) c = "I";
          else if (col == 7'd15) c = "L";
          else if (col == 7'd16) c = "E";
          else if (col == 7'd17) c = "S";
          else if (col >= 7'd19 && col <= 7'd21)
            c = dec_at3(menu_job_count_i, 19, col);
          else if (col == 7'd23) c = "S";
          else if (col == 7'd24) c = "E";
          else if (col == 7'd25) c = "L";
          else if (col >= 7'd27 && col <= 7'd29)
            c = (menu_job_count_i == 8'd0) ? SPACE
                : dec_at3(menu_selected_i + 8'd1, 27, col);
          else if (col == 7'd32) c = "P";
          else if (col == 7'd33) c = "A";
          else if (col == 7'd34) c = "G";
          else if (col == 7'd35) c = "E";
          else if (col >= 7'd37 && col <= 7'd38)
            c = dec_at2(page_no, 37, col);
          else if (col == 7'd39) c = "/";
          else if (col >= 7'd40 && col <= 7'd41)
            c = dec_at2(total_pages, 40, col);
        end
        6'd20: c = text_at(TXT_FOOTER, 68, col);
        6'd21: c = text_at(TXT_KEYS, 40, col);
        6'd22: begin
          if (col == 7'd0) c = "S";
          else if (col == 7'd1) c = "D";
          else if (col == 7'd3) c = sd_ok_i ? "O" : "N";
          else if (col == 7'd4) c = sd_ok_i ? "K" : "O";
          else if (col == 7'd6) c = "F";
          else if (col == 7'd7) c = "A";
          else if (col == 7'd8) c = "T";
          else if (col == 7'd10) c = fat_ok_i ? "O" : "N";
          else if (col == 7'd11) c = fat_ok_i ? "K" : "O";
          else if (col == 7'd14) c = "P";
          else if (col == 7'd15) c = "A";
          else if (col == 7'd16) c = "G";
          else if (col == 7'd17) c = "E";
          else if (col == 7'd19) c = "3";
          else if (col == 7'd21) c = "M";
          else if (col == 7'd22) c = "E";
          else if (col == 7'd23) c = "N";
          else if (col == 7'd24) c = "U";
        end
        default: c = SPACE;
        endcase
      end
      menu_char = c;
    end
  endfunction

  function automatic logic [7:0] menu_attr(input logic [5:0] row);
    automatic logic [7:0] slot;
    begin
      menu_attr = ATTR_MENU;
      slot = 8'd0;
      // Only rows 2..9 can carry the reverse-video cursor; rows 23..45 are
      // blank and must not inherit the selected-row attribute.
      if ((row >= 6'd2) && (row <= 6'd9)) begin
        slot = menu_page_i + 8'(row - 6'd2);
        if ((slot < menu_job_count_i) && (slot == menu_selected_i))
          menu_attr = ATTR_MENU_SEL;
      end
    end
  endfunction

  function automatic logic [14:0] m_at(input logic [4:0] idx);
    // `idx` is the packed field index 0..14, which is architectural M1..M15.
    // The BESM-6 M0 is the constant zero and is not stored.  Icarus does not
    // support a variable base part-select on a struct member; a case with
    // constant selects is equivalent and synthesizes to a mux.
    case (idx)
      5'd0:  m_at = dbg_m[0   +: 15];
      5'd1:  m_at = dbg_m[15  +: 15];
      5'd2:  m_at = dbg_m[30  +: 15];
      5'd3:  m_at = dbg_m[45  +: 15];
      5'd4:  m_at = dbg_m[60  +: 15];
      5'd5:  m_at = dbg_m[75  +: 15];
      5'd6:  m_at = dbg_m[90  +: 15];
      5'd7:  m_at = dbg_m[105 +: 15];
      5'd8:  m_at = dbg_m[120 +: 15];
      5'd9:  m_at = dbg_m[135 +: 15];
      5'd10: m_at = dbg_m[150 +: 15];
      5'd11: m_at = dbg_m[165 +: 15];
      5'd12: m_at = dbg_m[180 +: 15];
      5'd13: m_at = dbg_m[195 +: 15];
      5'd14: m_at = dbg_m[210 +: 15];
      default: m_at = 15'd0;
    endcase
  endfunction

  // ── status line characters ───────────────────────────────────────────
  // Same grouped-octal layout as oct_field_char, but the 22 digits come from
  // the precomputed arrays: no 64-bit variable shift in the per-cell path.
  function automatic logic [7:0] status_oct_field(input logic which,
                                                   input int start,
                                                   input logic [6:0] col);
    automatic int off, loc, lead, n;
    automatic logic [2:0] d;
    begin
      off = int'(col) - start;
      status_oct_field = SPACE;
      if (off >= 0) begin
        lead = STATUS_OCT_DIGITS % 3;
        if (lead == 0)
          lead = 3;
        if (off < lead) begin
          d = which ? cycles_digits_q[off] : retired_digits_q[off];
          status_oct_field = 8'h30 + {5'd0, d};
        end else begin
          loc = off - lead;
          if ((loc % 4) != 0) begin
            n = lead + (loc / 4) * 3 + (loc % 4) - 1;
            if (n < STATUS_OCT_DIGITS) begin
              d = which ? cycles_digits_q[n] : retired_digits_q[n];
              status_oct_field = 8'h30 + {5'd0, d};
            end
          end
        end
      end
    end
  endfunction

  function automatic logic [7:0] status_char(input logic [ROW_W-1:0] row,
                                             input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    automatic logic [7:0] core_0, core_1, core_2, core_3;
    automatic logic [7:0] st_0, st_1, st_2, st_3;
    automatic logic [7:0] pn_0, pn_1, pn_2, pn_3;
    c = SPACE;

    core_0 = core_mode_i ? "P" : "G";
    core_1 = core_mode_i ? "I" : "O";
    core_2 = core_mode_i ? "P" : "L";
    core_3 = core_mode_i ? "E" : "D";

    if (trap_i) begin
      st_0 = "T"; st_1 = "R"; st_2 = "A"; st_3 = "P";
    end else if (halt_i) begin
      st_0 = "H"; st_1 = "A"; st_2 = "L"; st_3 = "T";
    end else begin
      st_0 = "R"; st_1 = "U"; st_2 = "N"; st_3 = " ";
    end

    case (page_sel_i)
      2'd0: begin pn_0 = "A"; pn_1 = "C"; pn_2 = "P"; pn_3 = "U"; end
      2'd1: begin pn_0 = "T"; pn_1 = "E"; pn_2 = "R"; pn_3 = "M"; end
      2'd2: begin pn_0 = "D"; pn_1 = "B"; pn_2 = "G"; pn_3 = " "; end
      default: begin pn_0 = "M"; pn_1 = "E"; pn_2 = "N"; pn_3 = "U"; end
    endcase

    if (row == 5'd0) begin
      // BESM-6  UP HH:MM:SS  RET <22 octal>  CPI(h) <4 hex>
      case (col)
        7'd0:  c = "B";
        7'd1:  c = "E";
        7'd2:  c = "S";
        7'd3:  c = "M";
        7'd4:  c = "-";
        7'd5:  c = "6";
        7'd7:  c = "U";
        7'd8:  c = "P";
        7'd10: c = 8'h30 + {4'd0, up_h10};
        7'd11: c = 8'h30 + {4'd0, up_h1};
        7'd12: c = ":";
        7'd13: c = 8'h30 + {4'd0, up_m10};
        7'd14: c = 8'h30 + {4'd0, up_m1};
        7'd15: c = ":";
        7'd16: c = 8'h30 + {4'd0, up_s10};
        7'd17: c = 8'h30 + {4'd0, up_s1};
        7'd19: c = "R";
        7'd20: c = "E";
        7'd21: c = "T";
        7'd53: c = "C";
        7'd54: c = "P";
        7'd55: c = "I";
        7'd56: c = "(";
        7'd57: c = "h";
        7'd58: c = ")";
        default: begin
          if (col >= 7'd23 && col <= 7'd51)
            c = status_oct_field(1'b0, 23, col);
          else if (col >= 7'd60 && col <= 7'd63)
            c = hex_at({48'd0, cpi_value}, 60, 4, col);
        end
      endcase
    end else if (row == 5'd1) begin
      // CORE PIPE  SD OK  FAT OK  RUN   PAGE 0 ACPU  CYC <22 octal>
      case (col)
        7'd0: c = "C";
        7'd1: c = "O";
        7'd2: c = "R";
        7'd3: c = "E";
        7'd5: c = core_0;
        7'd6: c = core_1;
        7'd7: c = core_2;
        7'd8: c = core_3;
        7'd10: c = "S";
        7'd11: c = "D";
        7'd13: c = sd_ok_i ? "O" : "N";
        7'd14: c = sd_ok_i ? "K" : "O";
        7'd16: c = "F";
        7'd17: c = "A";
        7'd18: c = "T";
        7'd20: c = fat_ok_i ? "O" : "N";
        7'd21: c = fat_ok_i ? "K" : "O";
        7'd23: c = st_0;
        7'd24: c = st_1;
        7'd25: c = st_2;
        7'd26: c = st_3;
        7'd28: c = "P";
        7'd29: c = "A";
        7'd30: c = "G";
        7'd31: c = "E";
        7'd33: c = 8'h30 + {6'd0, page_sel_i};
        7'd35: c = pn_0;
        7'd36: c = pn_1;
        7'd37: c = pn_2;
        7'd38: c = pn_3;
        7'd40: c = "C";
        7'd41: c = "Y";
        7'd42: c = "C";
        default: begin
          if (col >= 7'd44 && col <= 7'd72)
            c = status_oct_field(1'b1, 44, col);
          else
            c = SPACE;
        end
      endcase
    end

    status_char = c;
  endfunction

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

  function automatic logic [7:0] debug_cpi_char(input logic [6:0] col);
    automatic logic [7:0] c;
    c = SPACE;
    if (col == 7'd0) c = "C";
    else if (col == 7'd1) c = "P";
    else if (col == 7'd2) c = "I";
    else if (col == 7'd3) c = "(";
    else if (col == 7'd4) c = "h";
    else if (col == 7'd5) c = ")";
    else if (col >= 7'd7 && col <= 7'd10)
      c = hex_at({48'd0, cpi_value}, 7, 4, col);
    else if (col == 7'd13) c = "C";
    else if (col == 7'd14) c = "O";
    else if (col == 7'd15) c = "R";
    else if (col == 7'd16) c = "E";
    else if (col == 7'd18) c = core_mode_i ? "P" : "G";
    else if (col == 7'd19) c = core_mode_i ? "I" : "O";
    else if (col == 7'd20) c = core_mode_i ? "P" : "L";
    else if (col == 7'd21) c = core_mode_i ? "E" : "D";
    else if (col == 7'd24) c = "S";
    else if (col == 7'd25) c = "D";
    else if (col == 7'd27) c = sd_ok_i ? "O" : "N";
    else if (col == 7'd28) c = sd_ok_i ? "K" : "O";
    else if (col == 7'd31) c = "F";
    else if (col == 7'd32) c = "A";
    else if (col == 7'd33) c = "T";
    else if (col == 7'd35) c = fat_ok_i ? "O" : "N";
    else if (col == 7'd36) c = fat_ok_i ? "K" : "O";
    debug_cpi_char = c;
  endfunction

  function automatic logic [7:0] debug_halt_char(input logic [6:0] col);
    automatic logic [7:0] c;
    c = SPACE;
    if (col == 7'd0) c = "H";
    else if (col == 7'd1) c = "A";
    else if (col == 7'd2) c = "L";
    else if (col == 7'd3) c = "T";
    else if (col == 7'd5) c = halt_i ? "1" : "0";
    else if (col == 7'd7) c = "T";
    else if (col == 7'd8) c = "R";
    else if (col == 7'd9) c = "A";
    else if (col == 7'd10) c = "P";
    else if (col == 7'd12) c = trap_i ? "1" : "0";
    else if (col == 7'd14) c = "P";
    else if (col == 7'd15) c = "A";
    else if (col == 7'd16) c = "G";
    else if (col == 7'd17) c = "E";
    else if (col == 7'd19) c = dec_digit(8'(page_sel_i));
    else if (col == 7'd21) c = (page_sel_i == 2'd0) ? "A" :
                               (page_sel_i == 2'd1) ? "T" :
                               (page_sel_i == 2'd2) ? "D" : "M";
    else if (col == 7'd22) c = (page_sel_i == 2'd0) ? "C" :
                               (page_sel_i == 2'd1) ? "E" :
                               (page_sel_i == 2'd2) ? "B" : "E";
    else if (col == 7'd23) c = (page_sel_i == 2'd0) ? "P" :
                               (page_sel_i == 2'd1) ? "R" :
                               (page_sel_i == 2'd2) ? "G" : "N";
    else if (col == 7'd24) c = (page_sel_i == 2'd0) ? "U" :
                               (page_sel_i == 2'd1) ? "M" :
                               (page_sel_i == 2'd2) ? " " : "U";
    debug_halt_char = c;
  endfunction

  // C: 15-bit register value plus the apply-C flag.  R: all six bits in two
  // groups of three, with the historical two-digit octal value alongside.
  function automatic logic [7:0] debug_small_char(input logic [ROW_W-1:0] row,
                                                  input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    c = SPACE;
    if (row == 6'd3) begin
      if (col == 7'd0) c = "R";
      else if (col >= 7'd2 && col <= 7'd4)
        c = dbg_r[5'd7 - col] ? "1" : "0";
      else if (col == 7'd5) c = SPACE;
      else if (col >= 7'd6 && col <= 7'd8)
        c = dbg_r[5'd8 - col] ? "1" : "0";
      else if (col == 7'd10) c = "=";
      else if (col >= 7'd12 && col <= 7'd13)
        c = oct_field_char({58'd0, dbg_r}, 2, 12, col);
    end else if (row == 6'd4) begin
      if (col == 7'd0) c = "C";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, dbg_c_o}, 5, 2, col);
      else if (col == 7'd9) c = "A";
      else if (col == 7'd10) c = "C";
      else if (col == 7'd11) c = "T";
      else if (col == 7'd13) c = dbg_c_active ? "1" : "0";
    end else if (row == 6'd5) begin
      if (col == 7'd0) c = "K";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, dbg_k[14:0]}, 5, 2, col);
    end else if (row == 6'd6) begin
      if (col == 7'd0) c = "H";
      else if (col >= 7'd2 && col <= 7'd7)
        c = oct_field_char({49'd0, dbg_h[14:0]}, 5, 2, col);
    end
    debug_small_char = c;
  endfunction

  function automatic logic [7:0] debug_char(input logic [ROW_W-1:0] row,
                                            input logic [COL_W-1:0] col);
    automatic logic [7:0] c;
    automatic logic [4:0] mi;
    automatic int rcol;
    c = SPACE;
    rcol = int'(col) - 40;

    if (!WIDE128) begin
      // 80-column fallback: main registers left, auxiliary right.  This is a
      // second column, not a second register on the same line: every entry
      // still has its own line in its own column.
      if (col == 7'd38 && row <= 6'd24) c = "|";

      if (row == 6'd0) begin
        if (col <= 7'd11) c = text_at(TXT_DBG_TITLE, 12, int'(col));
        else if (col >= 7'd40 && col <= 7'd48)
          c = text_at(TXT_DBG_AUX, 9, rcol);
      end else if (row == 6'd1) begin
        if (col == 7'd0) c = "A";
        else if (col >= 7'd2 && col <= 7'd22)
          c = oct_field_char({16'd0, dbg_a}, 16, 2, col);
        else if (col == 7'd40) c = "P";
        else if (col == 7'd41) c = "C";
        else if (col >= 7'd43 && col <= 7'd48)
          c = oct_field_char({49'd0, dbg_pc}, 5, 43, col);
      end else if (row == 6'd2) begin
        if (col == 7'd0) c = "Y";
        else if (col >= 7'd2 && col <= 7'd22)
          c = oct_field_char({16'd0, dbg_y}, 16, 2, col);
        else if (col == 7'd40) c = "E";
        else if (col == 7'd41) c = "A";
        else if (col >= 7'd43 && col <= 7'd48)
          c = oct_field_char({49'd0, dbg_ea}, 5, 43, col);
      end else if (row >= 6'd3 && row <= 6'd6) begin
        if (col <= 7'd13) c = debug_small_char(row, col);
        else if (row != 6'd6 && col == 7'd40) c = (row == 6'd3) ? "S" :
                                                  (row == 6'd4) ? "I" : "M";
        else if (row != 6'd6 && col == 7'd41) c = (row == 6'd3) ? "T" :
                                                  (row == 6'd4) ? "R" : "M";
        else if (row != 6'd6 && col == 7'd42) c = (row == 6'd3) ? "G" :
                                                  (row == 6'd4) ? "Q" : "U";
        else if (row == 6'd3 && col == 7'd44) c = oct_digit(dbg_stage);
        else if (row == 6'd4 && col >= 7'd44 && col <= 7'd45)
          c = oct_field_char({58'd0, dbg_irq}, 2, 44, col);
        else if (row == 6'd5 && col == 7'd44)
          c = dbg_mmu_fault ? "1" : "0";
        else if (row == 6'd6 && col >= 7'd40 && col <= 7'd61)
          c = text_at(TXT_DBG_HLEG, 22, rcol);
      end else if (row >= 6'd7 && row <= 6'd22) begin
        mi = 5'(int'(row) - 7);
        if (col == 7'd0) c = "M";
        else if (col == 7'd1) c = (mi >= 5'd10) ? "1" : dec_digit(8'(mi));
        else if (col == 7'd2) c = (mi >= 5'd10) ? dec_digit(8'(mi)) : SPACE;
        else if (col >= 7'd5 && col <= 7'd10)
          c = oct_field_char({49'd0, (mi == 5'd0) ? 15'd0 : m_at(mi - 5'd1)},
                             5, 5, col);
        else if (row == 6'd7 && col == 7'd40) c = "I";
        else if (row == 6'd7 && col == 7'd41) c = "R";
        else if (row == 6'd7 && col >= 7'd43 && col <= 7'd63)
          c = oct_field_char({16'd0, dbg_opcode}, 16, 43, col);
        else if (row == 6'd8 && col == 7'd40) c = "P";
        else if (row == 6'd8 && col == 7'd41) c = "T";
        else if (row == 6'd8 && col == 7'd42) c = "E";
        else if (row == 6'd8 && col >= 7'd44 && col <= 7'd64)
          c = oct_field_char({16'd0, dbg_pte}, 16, 44, col);
        else if (row == 6'd10 && col == 7'd40) c = "R";
        else if (row == 6'd10 && col == 7'd41) c = "E";
        else if (row == 6'd10 && col == 7'd42) c = "T";
        else if (row == 6'd10 && col >= 7'd44 && col <= 7'd72)
          c = status_oct_field(1'b0, 44, col);
        else if (row == 6'd11 && col == 7'd40) c = "C";
        else if (row == 6'd11 && col == 7'd41) c = "Y";
        else if (row == 6'd11 && col == 7'd42) c = "C";
        else if (row == 6'd11 && col >= 7'd44 && col <= 7'd72)
          c = status_oct_field(1'b1, 44, col);
        else if (row == 6'd13 && col >= 7'd40)
          c = debug_cpi_char(7'(rcol));
        else if (row == 6'd14 && col >= 7'd40)
          c = debug_halt_char(7'(rcol));
      end else if (row == 6'd23) begin
        c = text_at(TXT_DBG_M0LEG, 36, int'(col));
      end else if (row == 6'd24) begin
        c = text_at(TXT_DBG_CLEG80, 18, int'(col));
      end
    end

    if (WIDE128) begin
    // 128-column single-column layout: one register per line.
    if (row == 6'd0) begin
      c = text_at(TXT_DBG_TITLE, 12, int'(col));
    end else if (row == 6'd1) begin
      if (col == 7'd0) c = "A";
      else if (col >= 7'd2 && col <= 7'd22)
        c = oct_field_char({16'd0, dbg_a}, 16, 2, col);
    end else if (row == 6'd2) begin
      if (col == 7'd0) c = "Y";
      else if (col >= 7'd2 && col <= 7'd22)
        c = oct_field_char({16'd0, dbg_y}, 16, 2, col);
    end else if (row >= 6'd3 && row <= 6'd6) begin
      if (col <= 7'd13) c = debug_small_char(row, col);
    end else if (row >= 6'd7 && row <= 6'd22) begin
      mi = 5'(int'(row) - 7);
      if (col == 7'd0) c = "M";
      else if (col == 7'd1) c = (mi >= 5'd10) ? "1" : dec_digit(8'(mi));
      else if (col == 7'd2) c = (mi >= 5'd10) ? dec_digit(8'(mi)) : SPACE;
      else if (col >= 7'd5 && col <= 7'd10)
        c = oct_field_char({49'd0, (mi == 5'd0) ? 15'd0 : m_at(mi - 5'd1)},
                           5, 5, col);
    end else if (row == 6'd23) begin
      c = text_at(TXT_DBG_SEP, 33, int'(col));
    end else if (row == 6'd24) begin
      if (col == 7'd0) c = "P";
      else if (col == 7'd1) c = "C";
      else if (col >= 7'd3 && col <= 7'd8)
        c = oct_field_char({49'd0, dbg_pc}, 5, 3, col);
    end else if (row == 6'd25) begin
      if (col == 7'd0) c = "E";
      else if (col == 7'd1) c = "A";
      else if (col >= 7'd3 && col <= 7'd8)
        c = oct_field_char({49'd0, dbg_ea}, 5, 3, col);
    end else if (row == 6'd26) begin
      case (col)
        7'd0: c = "S"; 7'd1: c = "T"; 7'd2: c = "G";
        7'd4: c = oct_digit(dbg_stage);
        default: c = SPACE;
      endcase
    end else if (row == 6'd27) begin
      if (col == 7'd0) c = "I";
      else if (col == 7'd1) c = "R";
      else if (col == 7'd2) c = "Q";
      else if (col >= 7'd4 && col <= 7'd5)
        c = oct_field_char({58'd0, dbg_irq}, 2, 4, col);
    end else if (row == 6'd28) begin
      if (col == 7'd0) c = "M";
      else if (col == 7'd1) c = "M";
      else if (col == 7'd2) c = "U";
      else if (col == 7'd4) c = dbg_mmu_fault ? "1" : "0";
    end else if (row == 6'd29) begin
      if (col == 7'd0) c = "I";
      else if (col == 7'd1) c = "R";
      else if (col >= 7'd3 && col <= 7'd23)
        c = oct_field_char({16'd0, dbg_opcode}, 16, 3, col);
    end else if (row == 6'd30) begin
      if (col == 7'd0) c = "P";
      else if (col == 7'd1) c = "T";
      else if (col == 7'd2) c = "E";
      else if (col >= 7'd4 && col <= 7'd24)
        c = oct_field_char({16'd0, dbg_pte}, 16, 4, col);
    end else if (row == 6'd31) begin
      if (col == 7'd0) c = "R";
      else if (col == 7'd1) c = "E";
      else if (col == 7'd2) c = "T";
      else if (col >= 7'd4 && col <= 7'd32)
        c = status_oct_field(1'b0, 4, col);
    end else if (row == 6'd32) begin
      if (col == 7'd0) c = "C";
      else if (col == 7'd1) c = "Y";
      else if (col == 7'd2) c = "C";
      else if (col >= 7'd4 && col <= 7'd32)
        c = status_oct_field(1'b1, 4, col);
    end else if (row == 6'd33) begin
      c = debug_cpi_char(col);
    end else if (row == 6'd34) begin
      c = debug_halt_char(col);
    end else if (row == 6'd35) begin
      c = text_at(TXT_DBG_RLEG, 40, int'(col));
    end else if (row == 6'd36) begin
      c = text_at(TXT_DBG_CLEG, 44, int'(col));
    end else if (row == 6'd37) begin
      c = text_at(TXT_DBG_M0LEG, 36, int'(col));
    end
    end

    debug_char = c;
  endfunction

  // ── memory-dump page characters (logical rows 0..27) ─────────────────
  // Three 48-bit words per row (address + 3 x 21-character grouped-octal
  // words).  The integration commits a 48-word window (16 rows x 3 words);
  // `word` is the word selected by dump_idx_o for this cell, and `base` is the
  // word address of the first word in the window.
  function automatic logic [7:0] mem_char(input logic [ROW_W-1:0] row,
                                           input logic [COL_W-1:0] col,
                                           input logic [47:0] word,
                                           input logic [16:0] base,
                                           input logic valid);
    automatic logic [7:0] c;
    automatic logic [16:0] row_addr;
    c = SPACE;
    row_addr = base + 17'((row - 5'(TEXT_TOP)) * MEM_WPR);

    if (row == 5'd0) begin
      // BESM-6 MEMORY DUMP  BASE <5/6>  PC <5>  EA <5>
      case (col)
        7'd0: c = "B"; 7'd1: c = "E"; 7'd2: c = "S"; 7'd3: c = "M";
        7'd4: c = "-"; 7'd5: c = "6";
        7'd7: c = "M"; 7'd8: c = "E"; 7'd9: c = "M"; 7'd10: c = "O";
        7'd11: c = "R"; 7'd12: c = "Y"; 7'd14: c = "D"; 7'd15: c = "U";
        7'd16: c = "M"; 7'd17: c = "P";
        7'd20: c = "B"; 7'd21: c = "A"; 7'd22: c = "S"; 7'd23: c = "E";
        7'd34: c = "P"; 7'd35: c = "C";
        7'd45: c = "E"; 7'd46: c = "A";
        default: begin
          if (col >= 7'd25 && col < 7'(25 + MEM_ADDR_DIGITS))
            c = oct_addr_char(base, MEM_ADDR_DIGITS, 25, col);
          else if (col >= 7'd37 && col <= 7'd42)
            c = oct_field_char({49'd0, dbg_pc}, 5, 37, col);
          else if (col >= 7'd48 && col <= 7'd53)
            c = oct_field_char({49'd0, dbg_ea}, 5, 48, col);
        end
      endcase
    end else if (row == 5'd1) begin
      // Column header: +k at each of the MEM_WPR word starts.
      case (col)
        7'd0: c = "A"; 7'd1: c = "D"; 7'd2: c = "D"; 7'd3: c = "R";
        default: begin
          for (int k = 0; k < MEM_WPR; k = k + 1) begin
            if (col == 7'(MEM_WORD0 + k * MEM_WORD_STRIDE))
              c = "+";
            else if (col == 7'(MEM_WORD0 + k * MEM_WORD_STRIDE + 1))
              c = dec_digit(8'(k));
          end
        end
      endcase
    end else if (row >= ROW_W'(TEXT_TOP) && row < ROW_W'(TEXT_TOP + MEM_ROWS)) begin
      if (col < 7'(MEM_ADDR_DIGITS)) begin
        c = oct_addr_char(row_addr, MEM_ADDR_DIGITS, 0, col);
      end else if (valid) begin
        for (int k = 0; k < MEM_WPR; k = k + 1) begin
          if ((col >= 7'(MEM_WORD0 + k * MEM_WORD_STRIDE)) &&
              (col <= 7'(MEM_WORD0 + k * MEM_WORD_STRIDE + 20)))
            c = oct_field_char({16'd0, word}, 16,
                               MEM_WORD0 + k * MEM_WORD_STRIDE, col);
        end
      end
    end else if (row == ROW_W'(MEM_LEGEND_ROW)) begin
      // Key legend below the data rows.
      case (col)
        7'd0: c = "K"; 7'd1: c = "E"; 7'd2: c = "Y"; 7'd3: c = "S";
        7'd5: c = "U"; 7'd6: c = "P"; 7'd7: c = "/"; 7'd8: c = "D";
        7'd9: c = "N"; 7'd10: c = "="; 7'd11: c = "R"; 7'd12: c = "O";
        7'd13: c = "W"; 7'd15: c = "P"; 7'd16: c = "G"; 7'd17: c = "U";
        7'd18: c = "P"; 7'd19: c = "/"; 7'd20: c = "P"; 7'd21: c = "G";
        7'd22: c = "D"; 7'd23: c = "N"; 7'd24: c = "="; 7'd25: c = "P";
        7'd26: c = "A"; 7'd27: c = "G"; 7'd28: c = "E";
        7'd30: c = "P"; 7'd31: c = "="; 7'd32: c = "P"; 7'd33: c = "C";
        7'd35: c = "E"; 7'd36: c = "="; 7'd37: c = "E"; 7'd38: c = "A";
        7'd40: c = "N"; 7'd41: c = "="; 7'd42: c = "M"; 7'd43: c = "R";
        7'd44: c = "E"; 7'd45: c = "G";
        7'd47: c = "R"; 7'd48: c = "="; 7'd49: c = "R"; 7'd50: c = "F";
        7'd51: c = "R"; 7'd52: c = "S"; 7'd53: c = "H";
        default: c = SPACE;
      endcase
    end else if (row == ROW_W'(MEM_LEGEND_ROW + 1)) begin
      if (col >= 7'd0 && col <= 7'd30) begin
        case (col)
          7'd0: c = "M"; 7'd1: c = "0"; 7'd2: c = "="; 7'd3: c = "0";
          7'd5: c = "C"; 7'd6: c = "O"; 7'd7: c = "N"; 7'd8: c = "S";
          7'd9: c = "T"; 7'd11: c = "M"; 7'd12: c = "1"; 7'd13: c = "5";
          7'd15: c = "="; 7'd17: c = "S"; 7'd18: c = "T"; 7'd19: c = "A";
          7'd20: c = "C"; 7'd21: c = "K"; 7'd23: c = "P"; 7'd24: c = "T";
          7'd25: c = "R"; 7'd27: c = "D"; 7'd28: c = "E"; 7'd29: c = "C";
          default: c = SPACE;
        endcase
      end
    end else if (row == ROW_W'(MEM_LEGEND_ROW + 2)) begin
      if (col >= 7'd0 && col <= 7'd31) begin
        case (col)
          7'd0: c = "O"; 7'd1: c = "C"; 7'd2: c = "T"; 7'd3: c = "A";
          7'd4: c = "L"; 7'd6: c = "G"; 7'd7: c = "R"; 7'd8: c = "O";
          7'd9: c = "U"; 7'd10: c = "P"; 7'd11: c = "S"; 7'd13: c = "O";
          7'd14: c = "F"; 7'd16: c = "3"; 7'd18: c = "F"; 7'd19: c = "R";
          7'd20: c = "O"; 7'd21: c = "M"; 7'd23: c = "R"; 7'd24: c = "I";
          7'd25: c = "G"; 7'd26: c = "H"; 7'd27: c = "T";
          default: c = SPACE;
        endcase
      end
    end

    mem_char = c;
  endfunction

  // Format engine source: this is the only consumer of debug_char/mem_char/
  // menu_char in the frame path.  It runs during vblank (2 clocks per cell),
  // not in the pixel scan.
  function automatic logic [15:0] page_pre_cell(
      input logic [ROW_W-1:0] row,
      input logic [COL_W-1:0] col);
    automatic logic [ROW_W-1:0] lr;
    lr = row - ROW_W'(TEXT_TOP);
    if (page_sel_i == 2'd2) begin
      if (mem_view_i)
        page_pre_cell = {ATTR_DBG,
                         mem_char(lr, col, dump_rdata_i, dump_base_i,
                                  dump_valid_i)};
      else
        page_pre_cell = {ATTR_DBG, debug_char(lr, col)};
    end else begin
      page_pre_cell = {menu_attr(lr), menu_char(lr, col)};
    end
  endfunction

  function automatic logic [23:0] palette(input logic [1:0] idx);
    case (idx)
      2'd0: palette = 24'hC0C0C0;
      2'd1: palette = 24'h00FF66;
      2'd2: palette = 24'h00C8FF;
      default: palette = 24'hFFD040;
    endcase
  endfunction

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

  generate
    if (WIDE128) begin : g_wide_font
      besm6_font5x10 u_font (
        .code  (fb_q[7:0]),
        .row   (vc_d1[3:0]),
        .bitmap(glyph_bits)
      );
    end else begin : g_narrow_font
      besm6_font8x16 u_font (
        .code  (fb_q[7:0]),
        .row   (vc_d1[3:0]),
        .bitmap(glyph_bits)
      );
    end
  endgenerate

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
  generate
    if (!COMPACT_PAGES) begin : g_full_storage
      always_ff @(posedge clk) begin
        if (rst) begin
          p0_q <= 24'd0;
          p1_q <= 24'd0;
        end else begin
          if (init_busy) begin
            page0_mem[init_idx] <= pg_store({8'h00, ATTR_ACPU, SPACE});
            page1_mem[init_idx] <= pg_store({8'h00, ATTR_TERM, SPACE});
          end else begin
            if (p0_we) page0_mem[p0_waddr] <= pg_store(p0_wdata);
            if (p1_we) page1_mem[p1_waddr] <= pg_store(p1_wdata);
          end
          p0_q <= pg_load(page0_mem[page0_raddr]);
          p1_q <= pg_load(page1_mem[page1_raddr]);
        end
      end
    end else begin : g_compact_storage
      always_ff @(posedge clk) begin
        if (rst) begin
          c_q <= 16'd0;
        end else begin
          if (c_we) c_page_mem[c_waddr] <= c_wdata;
          c_q <= c_page_mem[c_raddr];
        end
      end
    end
  endgenerate

  // ── renderer source selection ────────────────────────────────────────
  logic [ROW_W-1:0] rnd_lrow;
  always_comb begin
    rnd_lrow = {ROW_W{1'b0}};
    if (rnd_active && (rnd_row >= ROW_W'(TEXT_TOP)))
      rnd_lrow = rnd_row - ROW_W'(TEXT_TOP);
  end

  generate
    if (!COMPACT_PAGES) begin : g_full_render_src
      always_comb begin
        page0_raddr = {ACPU_ADDR_W{1'b0}};
        page1_raddr = {PAGE_ADDR_W{1'b0}};
        if (rnd_active && (rnd_row >= ROW_W'(TEXT_TOP))) begin
          page0_raddr = acpu_addr(top0, rnd_view0, rnd_lrow, rnd_col);
          page1_raddr = page_addr(top1, rnd_lrow, rnd_col);
        end
      end

      // Latch the generation tag only at the start of each rendered row.
      always_ff @(posedge clk) begin
        if (rst) begin
          rnd_gen0_cur <= 8'd0;
          rnd_gen1_cur <= 8'd0;
        end else if (rnd_active && (rnd_col == 7'd0) &&
                     (rnd_row >= ROW_W'(TEXT_TOP))) begin
          rnd_gen0_cur <= phys_gen0[acpu_phys_row(top0, rnd_view0, rnd_lrow)*8 +: 8];
          rnd_gen1_cur <= phys_gen1[phys_row(top1, rnd_lrow)*8 +: 8];
        end
      end

      always_comb begin
        logic [ROW_W-1:0] lr;
        logic [7:0] ch0, ch1;
        logic       v0, v1;

        ch0 = SPACE;
        ch1 = SPACE;
        v0  = 1'b0;
        v1  = 1'b0;
        lr  = {ROW_W{1'b0}};

        if (rnd_row_d >= ROW_W'(TEXT_TOP)) begin
          lr = rnd_row_d - ROW_W'(TEXT_TOP);
          v0 = (p0_q[23:16] == rnd_gen0_cur);
          v1 = (p1_q[23:16] == rnd_gen1_cur);
          if (v0) ch0 = p0_q[7:0];
          if (v1) ch1 = p1_q[7:0];
        end

        if (rnd_row_d < ROW_W'(TEXT_TOP))
          fb_wdata = status_q;
        else if (rnd_page == 2'd0)
          fb_wdata = v0 ? {p0_q[15:8], ch0} : {ATTR_ACPU, SPACE};
        else if (rnd_page == 2'd1) begin
          if ((lr == row1) && (rnd_col_d == col1))
            fb_wdata = {ATTR_CUR, ch1};
          else
            fb_wdata = v1 ? {p1_q[15:8], ch1} : {ATTR_TERM, SPACE};
        end else begin
          // DEBUG / MEMORY / MENU: pre-rendered page RAM, no formatter cone.
          fb_wdata = page_q;
        end
      end
    end else begin : g_compact_render_src
      always_comb begin
        c_raddr = {CPAGE_ADDR_W{1'b0}};
        if (rnd_active && (rnd_row >= ROW_W'(TEXT_TOP)) &&
            (rnd_lrow < ROW_W'(CPAGE_ROWS)))
          c_raddr = cpage_addr(c_top, rnd_lrow, rnd_col);
      end

      // Latch the shared-page generation only at the start of each row.
      always_ff @(posedge clk) begin
        if (rst) begin
          rnd_gen0_cur <= 8'd0;
          rnd_gen1_cur <= 8'd0;
        end else if (rnd_active && (rnd_col == 7'd0) &&
                     (rnd_row >= ROW_W'(TEXT_TOP)) &&
                     (rnd_lrow < ROW_W'(CPAGE_ROWS))) begin
          rnd_gen0_cur <= c_phys_gen[cphys_row(c_top, rnd_lrow)*8 +: 8];
        end
      end

      always_comb begin
        logic [ROW_W-1:0] lr;
        logic [7:0] ch;
        logic [7:0] attr;

        lr = {ROW_W{1'b0}};
        ch = SPACE;
        attr = ATTR_ACPU;
        if (rnd_row_d >= ROW_W'(TEXT_TOP))
          lr = rnd_row_d - ROW_W'(TEXT_TOP);

        if (rnd_row_d < ROW_W'(TEXT_TOP))
          fb_wdata = status_q;
        else if ((rnd_page == 2'd2) || (rnd_page == 2'd3))
          fb_wdata = page_q;
        else if (lr < ROW_W'(CPAGE_ROWS)) begin
          if (rnd_page == 2'd1) attr = ATTR_TERM;
          if (c_q[15:8] == rnd_gen0_cur) ch = c_q[7:0];
          if ((rnd_page == 2'd1) && (lr == c_row) && (rnd_col_d == c_col))
            fb_wdata = {ATTR_CUR, ch};
          else
            fb_wdata = {attr, ch};
        end else begin
          fb_wdata = {attr, SPACE};
        end
      end
    end
  endgenerate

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

  generate
    if (!COMPACT_PAGES) begin : g_full_write
      // ── ACPU page write engine (GOST stream) ─────────────────────────────
      // p0_wrapped records that the last printable character auto-wrapped to
      // the next row.  A following 0xFE must then NOT advance a second row,
      // otherwise a record that exactly fills the line (128 chars in WIDE128)
      // would leave a blank line.  A printable character after the wrap
      // clears the flag because it is written on the new row.
      always_comb begin
        p0_we = 1'b0;
        p0_waddr = {ACPU_ADDR_W{1'b0}};
        p0_wdata = {8'h00, ATTR_ACPU, SPACE};
        p0_next_top = top0;
        p0_next_row = row0;
        p0_next_col = col0;
        p0_next_wrapped = p0_wrapped;
        p0_scroll = 1'b0;
        p0_scroll_phys = {ACPU_ROW_W{1'b0}};
        p0_ff = 1'b0;

        if (!init_busy && print_we_i) begin
          if (print_char_i == 8'hFE) begin
            p0_next_col = {COL_W{1'b0}};
            p0_next_wrapped = 1'b0;
            if (!p0_wrapped) begin
              if (row0 == ROW_W'(PAGE_ROWS - 1)) begin
                p0_next_top = acpu_next_top(top0);
                p0_next_row = ROW_W'(PAGE_ROWS - 1);
                p0_scroll = 1'b1;
                p0_scroll_phys = acpu_row_add(top0, PAGE_ROWS);
              end else begin
                p0_next_row = row0 + ROW_W'(1);
              end
            end
          end else if (print_char_i == 8'hFD) begin
            p0_ff = 1'b1;
            p0_next_top = {ACPU_ROW_W{1'b0}};
            p0_next_row = {ROW_W{1'b0}};
            p0_next_col = {COL_W{1'b0}};
            p0_next_wrapped = 1'b0;
          end else begin
            p0_we = 1'b1;
            p0_waddr = acpu_addr(top0, {ACPU_ROW_W{1'b0}}, row0, col0);
            p0_wdata = {phys_gen0[acpu_phys_row(top0, {ACPU_ROW_W{1'b0}},
                                                row0)*8 +: 8],
                        ATTR_ACPU, gost_to_ascii(print_char_i)};
            if (col0 == COL_W'(PAGE_COLS - 1)) begin
              p0_next_col = {COL_W{1'b0}};
              p0_next_wrapped = 1'b1;
              if (row0 == ROW_W'(PAGE_ROWS - 1)) begin
                p0_next_top = acpu_next_top(top0);
                p0_next_row = ROW_W'(PAGE_ROWS - 1);
                p0_scroll = 1'b1;
                p0_scroll_phys = acpu_row_add(top0, PAGE_ROWS);
              end else begin
                p0_next_row = row0 + ROW_W'(1);
              end
            end else begin
              p0_next_col = col0 + COL_W'(1);
              p0_next_wrapped = 1'b0;
            end
          end
        end
      end

      always_ff @(posedge clk) begin
        if (rst) begin
          top0 <= {ACPU_ROW_W{1'b0}};
          row0 <= {ROW_W{1'b0}};
          col0 <= {COL_W{1'b0}};
          p0_wrapped <= 1'b0;
          p0_view <= {ACPU_ROW_W{1'b0}};
          p0_hist <= {ACPU_ROW_W{1'b0}};
          phys_gen0 <= {8*ACPU_ROWS{1'b0}};
        end else if (!init_busy) begin
          top0 <= p0_next_top;
          row0 <= p0_next_row;
          col0 <= p0_next_col;
          p0_wrapped <= p0_next_wrapped;
          if (p0_ff) begin
            p0_view <= {ACPU_ROW_W{1'b0}};
            p0_hist <= {ACPU_ROW_W{1'b0}};
          end else if ((page_sel_i == 2'd0) && scroll_home_i) begin
            p0_view <= p0_hist;
          end else if ((page_sel_i == 2'd0) && scroll_end_i) begin
            p0_view <= {ACPU_ROW_W{1'b0}};
          end else if ((page_sel_i == 2'd0) && scroll_pgup_i) begin
            p0_view <= ((p0_hist - p0_view) < ACPU_ROW_W'(ACPU_SCROLL_STEP))
                       ? p0_hist : (p0_view + ACPU_ROW_W'(ACPU_SCROLL_STEP));
          end else if ((page_sel_i == 2'd0) && scroll_pgdn_i) begin
            p0_view <= (p0_view < ACPU_ROW_W'(ACPU_SCROLL_STEP))
                       ? {ACPU_ROW_W{1'b0}}
                       : (p0_view - ACPU_ROW_W'(ACPU_SCROLL_STEP));
          end else if (p0_scroll && (p0_view != {ACPU_ROW_W{1'b0}})) begin
            // Freeze the viewed window while new output arrives.  Once the
            // history is full (view == MAX) the oldest row must be recycled.
            p0_view <= (p0_view < ACPU_ROW_W'(ACPU_MAX_VIEW))
                       ? (p0_view + ACPU_ROW_W'(1)) : p0_view;
          end
          if (p0_scroll && (p0_hist < ACPU_ROW_W'(ACPU_MAX_VIEW)))
            p0_hist <= p0_hist + ACPU_ROW_W'(1);
          if (p0_scroll)
            phys_gen0[p0_scroll_phys*8 +: 8] <=
              phys_gen0[p0_scroll_phys*8 +: 8] + 8'd1;
          if (p0_ff) begin
            for (int i = 0; i < ACPU_ROWS; i = i + 1)
              phys_gen0[i*8 +: 8] <= phys_gen0[i*8 +: 8] + 8'd1;
          end
        end
      end

      // ── terminal page write engine (ASCII stream) ────────────────────────
      always_comb begin
        logic [COL_W:0] tab_col;
        tab_col = 8'd0;
        p1_we = 1'b0;
        p1_waddr = {PAGE_ADDR_W{1'b0}};
        p1_wdata = {8'h00, ATTR_TERM, SPACE};
        p1_next_top = top1;
        p1_next_row = row1;
        p1_next_col = col1;
        p1_scroll = 1'b0;
        p1_scroll_phys = {ROW_W{1'b0}};
        p1_ff = 1'b0;

        if (!init_busy && term_we_i) begin
          if (term_char_i == 8'h0A || term_char_i == 8'h0D) begin
            p1_next_col = {COL_W{1'b0}};
            if (row1 == ROW_W'(PAGE_ROWS - 1)) begin
              p1_next_top = next_top(top1);
              p1_next_row = ROW_W'(PAGE_ROWS - 1);
              p1_scroll = 1'b1;
              p1_scroll_phys = top1;
            end else begin
              p1_next_row = row1 + ROW_W'(1);
            end
          end else if (term_char_i == 8'h0C) begin
            p1_ff = 1'b1;
            p1_next_top = {ROW_W{1'b0}};
            p1_next_row = {ROW_W{1'b0}};
            p1_next_col = {COL_W{1'b0}};
          end else if (term_char_i == 8'h08 || term_char_i == 8'h7F) begin
            if (col1 != {COL_W{1'b0}}) begin
              p1_next_col = col1 - COL_W'(1);
            end else if (row1 != {ROW_W{1'b0}}) begin
              p1_next_row = row1 - ROW_W'(1);
              p1_next_col = COL_W'(PAGE_COLS - 1);
            end
          end else if (term_char_i == 8'h09) begin
            tab_col = COL_SUM_W'(((col1 >> 3) + 1) << 3);
            if (tab_col >= COL_SUM_W'(PAGE_COLS)) begin
              p1_next_col = {COL_W{1'b0}};
              if (row1 == ROW_W'(PAGE_ROWS - 1)) begin
                p1_next_top = next_top(top1);
                p1_next_row = ROW_W'(PAGE_ROWS - 1);
                p1_scroll = 1'b1;
                p1_scroll_phys = top1;
              end else begin
                p1_next_row = row1 + ROW_W'(1);
              end
            end else begin
              p1_next_col = COL_W'(tab_col);
            end
          end else begin
            p1_we = 1'b1;
            p1_waddr = page_addr(top1, row1, col1);
            p1_wdata = {phys_gen1[phys_row(top1, row1)*8 +: 8], ATTR_TERM,
                        term_to_ascii(term_char_i)};
            if (col1 == COL_W'(PAGE_COLS - 1)) begin
              p1_next_col = {COL_W{1'b0}};
              if (row1 == ROW_W'(PAGE_ROWS - 1)) begin
                p1_next_top = next_top(top1);
                p1_next_row = ROW_W'(PAGE_ROWS - 1);
                p1_scroll = 1'b1;
                p1_scroll_phys = top1;
              end else begin
                p1_next_row = row1 + ROW_W'(1);
              end
            end else begin
              p1_next_col = col1 + COL_W'(1);
            end
          end
        end
      end

      always_ff @(posedge clk) begin
        if (rst) begin
          top1 <= {ROW_W{1'b0}};
          row1 <= {ROW_W{1'b0}};
          col1 <= {COL_W{1'b0}};
          phys_gen1 <= {8*PAGE_ROWS{1'b0}};
        end else if (!init_busy) begin
          top1 <= p1_next_top;
          row1 <= p1_next_row;
          col1 <= p1_next_col;
          if (p1_scroll)
            phys_gen1[p1_scroll_phys*8 +: 8] <=
              phys_gen1[p1_scroll_phys*8 +: 8] + 8'd1;
          if (p1_ff) begin
            for (int i = 0; i < PAGE_ROWS; i = i + 1)
              phys_gen1[i*8 +: 8] <= phys_gen1[i*8 +: 8] + 8'd1;
          end
        end
      end
    end else begin : g_compact_write
    always_comb begin
      logic [COL_W:0] tab_col;
      tab_col = 8'd0;
      c_we = 1'b0;
      c_waddr = {CPAGE_ADDR_W{1'b0}};
      c_wdata = {8'h00, SPACE};
      c_next_top = c_top;
      c_next_row = c_row;
      c_next_col = c_col;
      c_next_wrapped = c_wrapped;
      c_scroll = 1'b0;
      c_scroll_phys = {ROW_W{1'b0}};
      c_ff = 1'b0;

      if (init_busy) begin
        c_we = 1'b1;
        c_waddr = CPAGE_ADDR_W'(init_idx);
        c_wdata = {8'h00, SPACE};
      end else if (!c_clear) begin
        if (print_we_i) begin
          if (print_char_i == 8'hFE) begin
            c_next_col = {COL_W{1'b0}};
            c_next_wrapped = 1'b0;
            if (!c_wrapped) begin
              if (c_row == ROW_W'(CPAGE_ROWS - 1)) begin
                c_next_top = cnext_top(c_top);
                c_next_row = ROW_W'(CPAGE_ROWS - 1);
                c_scroll = 1'b1;
                c_scroll_phys = c_top;
              end else begin
                c_next_row = c_row + ROW_W'(1);
              end
            end
          end else if (print_char_i == 8'hFD) begin
            c_ff = 1'b1;
            c_next_top = {ROW_W{1'b0}};
            c_next_row = {ROW_W{1'b0}};
            c_next_col = {COL_W{1'b0}};
            c_next_wrapped = 1'b0;
          end else begin
            c_we = 1'b1;
            c_waddr = cpage_addr(c_top, c_row, c_col);
            c_wdata = {c_phys_gen[cphys_row(c_top, c_row)*8 +: 8],
                       gost_to_ascii(print_char_i)};
            if (c_col == COL_W'(CPAGE_COLS - 1)) begin
              c_next_col = {COL_W{1'b0}};
              c_next_wrapped = 1'b1;
              if (c_row == ROW_W'(CPAGE_ROWS - 1)) begin
                c_next_top = cnext_top(c_top);
                c_next_row = ROW_W'(CPAGE_ROWS - 1);
                c_scroll = 1'b1;
                c_scroll_phys = c_top;
              end else begin
                c_next_row = c_row + ROW_W'(1);
              end
            end else begin
              c_next_col = c_col + COL_W'(1);
              c_next_wrapped = 1'b0;
            end
          end
        end else if (term_we_i && (page_sel_i == 2'd1)) begin
          c_next_wrapped = 1'b0;
          if (term_char_i == 8'h0A || term_char_i == 8'h0D) begin
            c_next_col = {COL_W{1'b0}};
            if (c_row == ROW_W'(CPAGE_ROWS - 1)) begin
              c_next_top = cnext_top(c_top);
              c_next_row = ROW_W'(CPAGE_ROWS - 1);
              c_scroll = 1'b1;
              c_scroll_phys = c_top;
            end else begin
              c_next_row = c_row + ROW_W'(1);
            end
          end else if (term_char_i == 8'h0C) begin
            c_ff = 1'b1;
            c_next_top = {ROW_W{1'b0}};
            c_next_row = {ROW_W{1'b0}};
            c_next_col = {COL_W{1'b0}};
          end else if (term_char_i == 8'h08 || term_char_i == 8'h7F) begin
            if (c_col != {COL_W{1'b0}}) begin
              c_next_col = c_col - COL_W'(1);
            end else if (c_row != {ROW_W{1'b0}}) begin
              c_next_row = c_row - ROW_W'(1);
              c_next_col = COL_W'(CPAGE_COLS - 1);
            end
          end else if (term_char_i == 8'h09) begin
            tab_col = COL_SUM_W'(((c_col >> 3) + 1) << 3);
            if (tab_col >= COL_SUM_W'(CPAGE_COLS)) begin
              c_next_col = {COL_W{1'b0}};
              if (c_row == ROW_W'(CPAGE_ROWS - 1)) begin
                c_next_top = cnext_top(c_top);
                c_next_row = ROW_W'(CPAGE_ROWS - 1);
                c_scroll = 1'b1;
                c_scroll_phys = c_top;
              end else begin
                c_next_row = c_row + ROW_W'(1);
              end
            end else begin
              c_next_col = COL_W'(tab_col);
            end
          end else begin
            c_we = 1'b1;
            c_waddr = cpage_addr(c_top, c_row, c_col);
            c_wdata = {c_phys_gen[cphys_row(c_top, c_row)*8 +: 8],
                       term_to_ascii(term_char_i)};
            if (c_col == COL_W'(CPAGE_COLS - 1)) begin
              c_next_col = {COL_W{1'b0}};
              if (c_row == ROW_W'(CPAGE_ROWS - 1)) begin
                c_next_top = cnext_top(c_top);
                c_next_row = ROW_W'(CPAGE_ROWS - 1);
                c_scroll = 1'b1;
                c_scroll_phys = c_top;
              end else begin
                c_next_row = c_row + ROW_W'(1);
              end
            end else begin
              c_next_col = c_col + COL_W'(1);
            end
          end
        end
      end
    end

    always_ff @(posedge clk) begin
      if (rst) begin
        c_top <= {ROW_W{1'b0}};
        c_row <= {ROW_W{1'b0}};
        c_col <= {COL_W{1'b0}};
        c_wrapped <= 1'b0;
        c_text_page <= 2'd0;
        c_phys_gen <= {8*CPAGE_ROWS{1'b0}};
      end else if (!init_busy) begin
        if (c_clear) begin
          c_top <= {ROW_W{1'b0}};
          c_row <= {ROW_W{1'b0}};
          c_col <= {COL_W{1'b0}};
          c_wrapped <= 1'b0;
          c_text_page <= page_sel_i;
          for (int i = 0; i < CPAGE_ROWS; i = i + 1)
            c_phys_gen[i*8 +: 8] <= c_phys_gen[i*8 +: 8] + 8'd1;
        end else begin
          c_top <= c_next_top;
          c_row <= c_next_row;
          c_col <= c_next_col;
          c_wrapped <= c_next_wrapped;
          if (page_sel_i == 2'd0 || page_sel_i == 2'd1)
            c_text_page <= page_sel_i;
          if (c_scroll)
            c_phys_gen[c_scroll_phys*8 +: 8] <=
              c_phys_gen[c_scroll_phys*8 +: 8] + 8'd1;
          if (c_ff) begin
            for (int i = 0; i < CPAGE_ROWS; i = i + 1)
              c_phys_gen[i*8 +: 8] <= c_phys_gen[i*8 +: 8] + 8'd1;
          end
        end
      end
    end
    end
  endgenerate

endmodule

`endif  // BESM6_VIDEO_TEXT_SV

