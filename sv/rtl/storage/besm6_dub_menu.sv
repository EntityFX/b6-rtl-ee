// besm6_dub_menu -- BSRAM-backed FAT file menu for the SD dub loader.
//
// The menu is the policy layer between besm6_fat_dir_reader and the file
// streamer.  It collects up to 256 visible ``*.JOB`` or ``*.DUB`` 8.3
// root-directory entries:
//
//   Up / Down            move the cursor, wrapping at both ends
//   PgUp / PgDn          move one 8-entry video page, wrapping
//   Home / End           jump to the first / last entry
//   Enter                load the selected package
//   R                    rescan the root directory
//   Esc                  cancel the menu and hand the card to the SoC
//   F1 / F2 / F3         jump to the first / second / third package
//
// ``*.DUB`` entries are host-prepared, pre-encoded job images: the host tool
// (tools/make_tang60b_sd.py --dub or --examples-dir) converts the text .dub
// card to little-endian 48-bit words and stores those bytes under a stable
// 8.3 ``.DUB`` name.  There is no text encoder in the FPGA; a raw text .dub
// file must not be put on the card under a .DUB name.  MANIFEST.TXT maps the
// 8.3 name back to the original source path.
//
// List storage is deliberately NOT a register file.  Each entry is a 160-bit
// record in besm6_file_list (256 x 160-bit inferred BSRAM, ~3 BSRAM blocks).
// The menu keeps only counters, one selected-entry detail latch and eight
// visible names for the video page.  The FAT scanner writes records
// sequentially; the read engine fetches the selected record and refreshes the
// eight visible names after a page change.
//
// UART transcript (fixed 8N1 handshake, 8/9/10/11/12-byte lines):
//
//   ``MENU n\r\n``    file count (e.g. MENU 194)
//   ``SEL  n\r\n``    selected slot, 1-based (e.g. SEL  42)
//   ``PAGE n/m\r\n``  page indicator, 1-based (e.g. PAGE 1/25)
//   ``LOAD  \r\n``    load started
//   ``DONE  \r\n``    load committed
//   ``ERROR \r\n``    scan/load/card error
//   ``CANCEL\r\n``    user cancelled
//
// The word count is computed with a 32-cycle restoring divide by six, so no
// variable-width divider is inferred.  A file that ends mid-word is rounded
// up; besm6_job_image_loader zero-pads the final partial word.

`ifndef BESM6_DUB_MENU_SV
`define BESM6_DUB_MENU_SV

module besm6_dub_menu (
  input  logic        clk,
  input  logic        rst,

  // Start a scan (one-cycle pulse from the loader sequencer).
  input  logic        start_i,

  // Directory entries and status.
  input  logic        entry_valid_i,
  input  logic [87:0] entry_name_i,
  input  logic [31:0] entry_cluster_i,
  input  logic [31:0] entry_size_i,
  input  logic        scan_done_i,
  input  logic        scan_error_i,
  output logic        scan_begin_o,      // one-cycle pulse to dir_reader

  // Terminal keys (legacy special/char interface).
  input  logic [2:0]  key_special_i,
  input  logic        key_special_valid_i,
  input  logic [7:0]  key_char_i,
  input  logic        key_char_valid_i,

  // Clean menu pulses (UART and/or PS/2, ORed by the loader).  The pulse
  // interface has priority over the equivalent special/char form so the same
  // key never moves the cursor twice.
  input  logic        menu_up_i,
  input  logic        menu_down_i,
  input  logic        menu_page_up_i,
  input  logic        menu_page_down_i,
  input  logic        menu_home_i,
  input  logic        menu_end_i,
  input  logic        menu_enter_i,
  input  logic        menu_rescan_i,
  input  logic        menu_cancel_i,

  // Selected package and load handshake.
  output logic        load_start_o,      // one-cycle pulse
  output logic [31:0] load_cluster_o,
  output logic [31:0] load_size_o,
  output logic [31:0] load_word_count_o,
  input  logic        load_done_i,
  input  logic        load_error_i,
  output logic        cancel_o,          // one-cycle pulse: skip load

  // Status.
  output logic [7:0]  job_count_o,
  output logic [7:0]  selected_o,
  output logic [7:0]  page_o,            // first visible slot on the video page
  output logic [2:0]  state_o,
  output logic        ready_o,           // scan finished, keys accepted
  output logic        error_o,

  // The eight names visible on the current video page (slot 0 = LSB 88 bits).
  output logic [8*88-1:0] visible_names_o,

  // UART transmit stream (8N1 bytes accepted when tx_ready_i is high).
  output logic [7:0]  tx_data_o,
  output logic        tx_valid_o,
  input  logic        tx_ready_i
);
  localparam logic [2:0] ST_IDLE   = 3'd0;
  localparam logic [2:0] ST_SCAN   = 3'd1;
  localparam logic [2:0] ST_MENU   = 3'd2;
  localparam logic [2:0] ST_DIV    = 3'd3;
  localparam logic [2:0] ST_LOAD   = 3'd4;
  localparam logic [2:0] ST_DONE   = 3'd5;
  localparam logic [2:0] ST_ERROR  = 3'd6;
  localparam logic [2:0] ST_CANCEL = 3'd7;

  localparam logic [2:0] KEY_ENTER = 3'd1;
  localparam logic [2:0] KEY_ESC   = 3'd3;
  localparam logic [2:0] KEY_F1    = 3'd5;
  localparam logic [2:0] KEY_F2    = 3'd6;
  localparam logic [2:0] KEY_F3    = 3'd7;

  localparam logic [2:0] MSG_MENU   = 3'd0;
  localparam logic [2:0] MSG_SEL    = 3'd1;
  localparam logic [2:0] MSG_LOAD   = 3'd2;
  localparam logic [2:0] MSG_DONE   = 3'd3;
  localparam logic [2:0] MSG_ERROR  = 3'd4;
  localparam logic [2:0] MSG_CANCEL = 3'd5;
  localparam logic [2:0] MSG_PAGE   = 3'd6;

  localparam int MAX_SLOTS = 256;
  localparam int PAGE_ROWS = 8;
  localparam logic [7:0] PAGE_MASK = 8'hF8;

  logic [2:0]  state_q;
  logic [7:0]  job_count_q;
  logic [7:0]  selected_q;
  logic [7:0]  page_q;
  logic        error_q;

  // BSRAM list interface.
  logic        list_wr_en;
  logic [7:0]  list_wr_idx;
  logic [159:0] list_wr_data;
  logic        list_rd_en;
  logic [7:0]  list_rd_idx;
  logic [159:0] list_rd_data;
  logic        list_rd_valid;

  // The eight names shown on the current video page.
  logic [8*88-1:0] vis_names_q;

  // Selected-entry detail latch.
  logic        detail_start;
  logic        detail_valid_q;
  logic [7:0]  detail_sel_q;
  logic [31:0] sel_cluster_q;
  logic [31:0] sel_size_q;

  // Read/snapshot sequencer.
  localparam logic [1:0] RD_IDLE = 2'd0;
  localparam logic [1:0] RD_DETAIL = 2'd1;
  localparam logic [1:0] RD_SNAP = 2'd2;
  logic [1:0]  rd_state_q;
  logic [3:0]  rd_cnt_q;
  logic [7:0]  rd_page_q;
  logic [7:0]  rd_detail_idx_q;
  logic        detail_pending_q;
  logic        snap_pending_q;
  logic        snap_start;
  logic [7:0]  page_seen_q;

  logic [31:0] div_dividend_q;
  logic [31:0] div_quot_q;
  logic [3:0]  div_rem_q;
  logic [5:0]  div_cnt_q;
  logic [4:0]  div_shifted;
  logic [31:0] div_next;
  logic        div_started_q;
  logic        div_msb;

  logic [7:0]  sel_eff;
  logic [7:0]  sel_up;
  logic [7:0]  sel_down;
  logic [7:0]  page_up;
  logic [7:0]  page_down;
  logic [7:0]  last_page;
  logic [7:0]  total_pages;

  logic        msg_req;
  logic [2:0]  msg_kind_q;
  logic [15:0] msg_arg_q;

  // TX line queue.  Each entry carries its own length: 8 bytes for the
  // single-digit/status lines and up to 12 bytes for "PAGE 25/25\r\n".
  localparam int MSG_FIFO_DEPTH = 4;
  logic [99:0] msg_fifo_q [0:MSG_FIFO_DEPTH-1]; // {len[3:0], line[95:0]}
  logic [1:0]  msg_wr_q;
  logic [1:0]  msg_rd_q;
  logic [2:0]  msg_count_q;
  logic [95:0] tx_shift_q;
  logic [3:0]  tx_len_q;
  logic [3:0]  tx_idx_q;
  logic        tx_active_q;
  logic        tx_pending_q;
  logic        msg_push;
  logic        msg_pop;

  assign job_count_o = job_count_q;
  assign selected_o  = selected_q;
  assign page_o      = page_q;
  assign state_o     = state_q;
  assign ready_o     = (state_q == ST_MENU) || (state_q == ST_DIV) ||
                       (state_q == ST_LOAD) || (state_q == ST_DONE) ||
                       (state_q == ST_CANCEL);
  assign error_o     = error_q;
  assign visible_names_o = vis_names_q;

  // Return true for an 8.3 extension of "JOB" or "DUB".
  function automatic logic is_image(input logic [87:0] name);
    is_image =
      (((name[71:64] == 8'h4A) && (name[79:72] == 8'h4F) &&
        (name[87:80] == 8'h42)) ||                    // "JOB"
       ((name[71:64] == 8'h44) && (name[79:72] == 8'h55) &&
        (name[87:80] == 8'h42)));                     // "DUB"
  endfunction

  function automatic logic [159:0] make_record(input logic [87:0] name,
                                                input logic [31:0] cluster,
                                                input logic [31:0] size);
    make_record = 160'd0;
    make_record[87:0]    = name;
    make_record[119:88]  = cluster;
    make_record[151:120] = size;
    make_record[152]     = 1'b1;                       // valid
    make_record[153]     = (name[87:80] == 8'h42);     // .DUB
  endfunction

  function automatic logic [95:0] encode_msg(input logic [2:0] kind,
                                              input logic [15:0] arg);
    automatic logic [95:0] line;
    automatic logic [7:0] v, page, total;
    automatic int p;
    begin
      line = 96'd0;
      v = arg[7:0];
      p = 0;

      case (kind)
        MSG_MENU: begin
          line[p*8 +: 8] = "M"; p = p + 1;
          line[p*8 +: 8] = "E"; p = p + 1;
          line[p*8 +: 8] = "N"; p = p + 1;
          line[p*8 +: 8] = "U"; p = p + 1;
          line[p*8 +: 8] = " "; p = p + 1;
          if (v >= 8'd100) begin
            line[p*8 +: 8] = 8'h30 + (v / 8'd100); p = p + 1;
            line[p*8 +: 8] = 8'h30 + ((v / 8'd10) % 8'd10); p = p + 1;
          end else if (v >= 8'd10) begin
            line[p*8 +: 8] = 8'h30 + (v / 8'd10); p = p + 1;
          end
          line[p*8 +: 8] = 8'h30 + (v % 8'd10); p = p + 1;
          line[p*8 +: 8] = 8'h0D; p = p + 1;
          line[p*8 +: 8] = 8'h0A;
        end
        MSG_SEL: begin
          line[p*8 +: 8] = "S"; p = p + 1;
          line[p*8 +: 8] = "E"; p = p + 1;
          line[p*8 +: 8] = "L"; p = p + 1;
          line[p*8 +: 8] = " "; p = p + 1;
          line[p*8 +: 8] = " "; p = p + 1;
          if (v >= 8'd100) begin
            line[p*8 +: 8] = 8'h30 + (v / 8'd100); p = p + 1;
            line[p*8 +: 8] = 8'h30 + ((v / 8'd10) % 8'd10); p = p + 1;
          end else if (v >= 8'd10) begin
            line[p*8 +: 8] = 8'h30 + (v / 8'd10); p = p + 1;
          end
          line[p*8 +: 8] = 8'h30 + (v % 8'd10); p = p + 1;
          line[p*8 +: 8] = 8'h0D; p = p + 1;
          line[p*8 +: 8] = 8'h0A;
        end
        MSG_PAGE: begin
          page  = arg[7:0];
          total = arg[15:8];
          line[p*8 +: 8] = "P"; p = p + 1;
          line[p*8 +: 8] = "A"; p = p + 1;
          line[p*8 +: 8] = "G"; p = p + 1;
          line[p*8 +: 8] = "E"; p = p + 1;
          line[p*8 +: 8] = " "; p = p + 1;
          if (page >= 8'd10) begin
            line[p*8 +: 8] = 8'h30 + (page / 8'd10); p = p + 1;
          end
          line[p*8 +: 8] = 8'h30 + (page % 8'd10); p = p + 1;
          line[p*8 +: 8] = "/"; p = p + 1;
          if (total >= 8'd10) begin
            line[p*8 +: 8] = 8'h30 + (total / 8'd10); p = p + 1;
          end
          line[p*8 +: 8] = 8'h30 + (total % 8'd10); p = p + 1;
          line[p*8 +: 8] = 8'h0D; p = p + 1;
          line[p*8 +: 8] = 8'h0A;
        end
        MSG_LOAD: begin
          line[7:0] = "L"; line[15:8] = "O"; line[23:16] = "A";
          line[31:24] = "D"; line[39:32] = " "; line[47:40] = " ";
          line[55:48] = 8'h0D; line[63:56] = 8'h0A;
        end
        MSG_DONE: begin
          line[7:0] = "D"; line[15:8] = "O"; line[23:16] = "N";
          line[31:24] = "E"; line[39:32] = " "; line[47:40] = " ";
          line[55:48] = 8'h0D; line[63:56] = 8'h0A;
        end
        MSG_CANCEL: begin
          line[7:0] = "C"; line[15:8] = "A"; line[23:16] = "N";
          line[31:24] = "C"; line[39:32] = "E"; line[47:40] = "L";
          line[55:48] = 8'h0D; line[63:56] = 8'h0A;
        end
        default: begin
          line[7:0] = "E"; line[15:8] = "R"; line[23:16] = "R";
          line[31:24] = "O"; line[39:32] = "R"; line[47:40] = " ";
          line[55:48] = 8'h0D; line[63:56] = 8'h0A;
        end
      endcase
      encode_msg = line;
    end
  endfunction

  function automatic logic [3:0] encode_len(input logic [2:0] kind,
                                             input logic [15:0] arg);
    automatic logic [7:0] v, page, total;
    begin
      v = arg[7:0];
      page = arg[7:0];
      total = arg[15:8];
      case (kind)
        MSG_MENU, MSG_SEL: begin
          if (v >= 8'd100)
            encode_len = 4'd10;
          else if (v >= 8'd10)
            encode_len = 4'd9;
          else
            encode_len = 4'd8;
        end
        MSG_PAGE: begin
          encode_len = 4'd5 + ((page >= 8'd10) ? 4'd2 : 4'd1) + 4'd1 +
                       ((total >= 8'd10) ? 4'd2 : 4'd1) + 4'd2;
        end
        default: encode_len = 4'd8;
      endcase
    end
  endfunction

  // Keep the single-bit select out of the always_* process (Icarus 12 does not
  // support constant single-bit selects there).
  assign div_msb = div_dividend_q[31];

  always_comb begin
    div_shifted = {div_rem_q, div_msb};
    div_next    = (div_shifted >= 5'd6) ? ((div_quot_q << 1) | 32'd1)
                                        : (div_quot_q << 1);
    sel_eff     = (selected_q < job_count_q) ? selected_q : 8'd0;
    sel_up      = (selected_q == 8'd0) ? (job_count_q - 8'd1)
                                       : (selected_q - 8'd1);
    sel_down    = ((selected_q + 8'd1) >= job_count_q) ? 8'd0
                                                       : (selected_q + 8'd1);
    last_page   = (job_count_q == 8'd0) ? 8'd0
                                        : ((job_count_q - 8'd1) & PAGE_MASK);
    page_up     = (page_q == 8'd0) ? last_page
                                   : ((page_q - 8'(PAGE_ROWS)) & PAGE_MASK);
    page_down   = ((page_q + 8'(PAGE_ROWS)) >= job_count_q) ? 8'd0
                     : ((page_q + 8'(PAGE_ROWS)) & PAGE_MASK);
    total_pages = (job_count_q == 8'd0) ? 8'd1
                     : (((job_count_q - 8'd1) >> 3) + 8'd1);
  end

  // ---------------------------------------------------------------------
  // BSRAM record table.
  // ---------------------------------------------------------------------
  besm6_file_list #(
    .INDEX_W (8),
    .RECORD_W(160)
  ) u_list (
    .clk      (clk),
    .wr_en_i  (list_wr_en),
    .wr_idx_i (list_wr_idx),
    .wr_data_i(list_wr_data),
    .rd_en_i  (list_rd_en),
    .rd_idx_i (list_rd_idx),
    .rd_data_o(list_rd_data),
    .rd_valid_o(list_rd_valid)
  );

  // ---------------------------------------------------------------------
  // Menu / load FSM.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q        <= ST_IDLE;
      job_count_q    <= 8'd0;
      selected_q     <= 8'd0;
      page_q         <= 8'd0;
      error_q        <= 1'b0;
      list_wr_en     <= 1'b0;
      list_wr_idx    <= 8'd0;
      list_wr_data   <= 160'd0;
      div_dividend_q <= 32'd0;
      div_quot_q     <= 32'd0;
      div_rem_q      <= 4'd0;
      div_cnt_q      <= 6'd0;
      div_started_q  <= 1'b0;
      msg_req        <= 1'b0;
      msg_kind_q     <= MSG_MENU;
      msg_arg_q      <= 16'd0;
      scan_begin_o   <= 1'b0;
      load_start_o   <= 1'b0;
      load_cluster_o <= 32'd0;
      load_size_o    <= 32'd0;
      load_word_count_o <= 32'd0;
      cancel_o       <= 1'b0;
      detail_start   <= 1'b0;
      snap_start     <= 1'b0;
    end else begin
      scan_begin_o <= 1'b0;
      load_start_o <= 1'b0;
      cancel_o     <= 1'b0;
      list_wr_en   <= 1'b0;
      msg_req      <= 1'b0;
      detail_start <= 1'b0;
      snap_start   <= 1'b0;

      case (state_q)
        ST_IDLE: begin
          if (start_i) begin
            job_count_q <= 8'd0;
            selected_q  <= 8'd0;
            page_q      <= 8'd0;
            error_q     <= 1'b0;
            detail_start <= 1'b0;
            snap_start  <= 1'b0;
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        ST_SCAN: begin
          if (entry_valid_i && is_image(entry_name_i) &&
              (entry_size_i != 32'd0) && (job_count_q < 8'd255)) begin
            list_wr_en   <= 1'b1;
            list_wr_idx  <= job_count_q;
            list_wr_data <= make_record(entry_name_i, entry_cluster_i,
                                        entry_size_i);
            job_count_q  <= job_count_q + 8'd1;
          end

          if (scan_error_i) begin
            error_q   <= 1'b1;
            msg_req   <= 1'b1;
            msg_kind_q <= MSG_ERROR;
            msg_arg_q  <= 16'd0;
            state_q   <= ST_ERROR;
          end else if (scan_done_i) begin
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_MENU;
            msg_arg_q  <= {8'd0, job_count_q};
            selected_q <= 8'd0;
            page_q     <= 8'd0;
            detail_start <= 1'b1;
            snap_start <= 1'b1;
            state_q    <= ST_MENU;
          end
        end

        ST_MENU: begin
          if (menu_cancel_i ||
              (key_special_valid_i && (key_special_i == KEY_ESC))) begin
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_CANCEL;
            msg_arg_q  <= 16'd0;
            cancel_o   <= 1'b1;
            state_q    <= ST_CANCEL;
          end else if (menu_up_i) begin
            if (job_count_q != 8'd0) begin
              selected_q    <= sel_up;
              detail_start  <= 1'b1;
              if ((sel_up & PAGE_MASK) != page_q) begin
                page_q    <= (sel_up & PAGE_MASK);
                snap_start <= 1'b1;
                msg_req    <= 1'b1;
                msg_kind_q <= MSG_PAGE;
                msg_arg_q  <= {total_pages, ((sel_up & PAGE_MASK) >> 3) + 8'd1};
              end else begin
                msg_req    <= 1'b1;
                msg_kind_q <= MSG_SEL;
                msg_arg_q  <= {8'd0, sel_up} + 16'd1;
              end
            end
          end else if (menu_down_i) begin
            if (job_count_q != 8'd0) begin
              selected_q    <= sel_down;
              detail_start  <= 1'b1;
              if ((sel_down & PAGE_MASK) != page_q) begin
                page_q    <= (sel_down & PAGE_MASK);
                snap_start <= 1'b1;
                msg_req    <= 1'b1;
                msg_kind_q <= MSG_PAGE;
                msg_arg_q  <= {total_pages, ((sel_down & PAGE_MASK) >> 3) + 8'd1};
              end else begin
                msg_req    <= 1'b1;
                msg_kind_q <= MSG_SEL;
                msg_arg_q  <= {8'd0, sel_down} + 16'd1;
              end
            end
          end else if (menu_page_up_i || menu_page_down_i ||
                       menu_home_i || menu_end_i) begin
            if (job_count_q == 8'd0) begin
              // nothing to page
            end else if (menu_home_i || menu_end_i) begin
              selected_q <= menu_home_i ? 8'd0 : (job_count_q - 8'd1);
              page_q     <= menu_home_i ? 8'd0 : last_page;
              snap_start <= 1'b1;
              detail_start <= 1'b1;
              msg_req    <= 1'b1;
              msg_kind_q <= MSG_PAGE;
              msg_arg_q  <= {total_pages,
                             (menu_home_i ? 8'd0 : (last_page >> 3)) + 8'd1};
            end else begin
              selected_q <= menu_page_up_i ? page_up : page_down;
              page_q     <= menu_page_up_i ? page_up : page_down;
              snap_start <= 1'b1;
              detail_start <= 1'b1;
              msg_req    <= 1'b1;
              msg_kind_q <= MSG_PAGE;
              msg_arg_q  <= {total_pages,
                             ((menu_page_up_i ? page_up : page_down) >> 3) + 8'd1};
            end
          end else if (menu_rescan_i ||
                       (key_char_valid_i &&
                        ((key_char_i == 8'h52) || (key_char_i == 8'h72)))) begin
            job_count_q <= 8'd0;
            selected_q  <= 8'd0;
            page_q      <= 8'd0;
            detail_start <= 1'b0;
            snap_start  <= 1'b0;
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end else if (menu_enter_i ||
                       (key_special_valid_i && (key_special_i == KEY_ENTER))) begin
            if (job_count_q != 8'd0) begin
              selected_q     <= sel_eff;
              div_dividend_q <= 32'd0;
              div_quot_q     <= 32'd0;
              div_rem_q      <= 4'd0;
              div_cnt_q      <= 6'd0;
              div_started_q  <= 1'b0;
              state_q        <= ST_DIV;
            end
          end else if (key_special_valid_i) begin
            if ((key_special_i == KEY_F1) && (job_count_q >= 8'd1)) begin
              selected_q <= 8'd0;
              detail_start <= 1'b1;
              if (page_q != 8'd0) begin
                page_q <= 8'd0; snap_start <= 1'b1;
                msg_req <= 1'b1; msg_kind_q <= MSG_PAGE;
                msg_arg_q <= {total_pages, 8'd1};
              end else begin
                msg_req <= 1'b1; msg_kind_q <= MSG_SEL; msg_arg_q <= 16'd1;
              end
            end else if ((key_special_i == KEY_F2) && (job_count_q >= 8'd2)) begin
              selected_q <= 8'd1;
              detail_start <= 1'b1;
              if (page_q != 8'd0) begin
                page_q <= 8'd0; snap_start <= 1'b1;
                msg_req <= 1'b1; msg_kind_q <= MSG_PAGE;
                msg_arg_q <= {total_pages, 8'd1};
              end else begin
                msg_req <= 1'b1; msg_kind_q <= MSG_SEL; msg_arg_q <= 16'd2;
              end
            end else if ((key_special_i == KEY_F3) && (job_count_q >= 8'd3)) begin
              selected_q <= 8'd2;
              detail_start <= 1'b1;
              if (page_q != 8'd0) begin
                page_q <= 8'd0; snap_start <= 1'b1;
                msg_req <= 1'b1; msg_kind_q <= MSG_PAGE;
                msg_arg_q <= {total_pages, 8'd1};
              end else begin
                msg_req <= 1'b1; msg_kind_q <= MSG_SEL; msg_arg_q <= 16'd3;
              end
            end
          end
        end

        // Wait for the selected record to reach the detail latch, then run a
        // 32-cycle restoring divide by six: word_count = (size + 5) / 6.
        ST_DIV: begin
          if (!div_started_q) begin
            if (detail_valid_q && (detail_sel_q == selected_q)) begin
              div_dividend_q <= sel_size_q + 32'd5;
              div_quot_q     <= 32'd0;
              div_rem_q      <= 4'd0;
              div_cnt_q      <= 6'd0;
              div_started_q  <= 1'b1;
            end
          end else begin
            div_dividend_q <= div_dividend_q << 1;
            div_quot_q     <= div_next;
            div_rem_q      <= (div_shifted >= 5'd6)
                              ? ((div_shifted - 5'd6) & 4'hF)
                              : (div_shifted & 4'hF);
            if (div_cnt_q == 6'd31) begin
              load_cluster_o    <= sel_cluster_q;
              load_size_o       <= sel_size_q;
              load_word_count_o <= div_next;
              load_start_o      <= 1'b1;
              msg_req           <= 1'b1;
              msg_kind_q        <= MSG_LOAD;
              msg_arg_q         <= 16'd0;
              state_q           <= ST_LOAD;
            end else begin
              div_cnt_q <= div_cnt_q + 6'd1;
            end
          end
        end

        ST_LOAD: begin
          if (load_done_i) begin
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_DONE;
            msg_arg_q  <= 16'd0;
            state_q    <= ST_DONE;
          end else if (load_error_i) begin
            error_q    <= 1'b1;
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_ERROR;
            msg_arg_q  <= 16'd0;
            state_q    <= ST_ERROR;
          end
        end

        ST_DONE: begin
          if (menu_rescan_i ||
              (key_char_valid_i &&
               ((key_char_i == 8'h52) || (key_char_i == 8'h72)))) begin
            job_count_q <= 8'd0;
            selected_q  <= 8'd0;
            page_q      <= 8'd0;
            detail_start <= 1'b0;
            snap_start  <= 1'b0;
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        ST_ERROR: begin
          if (menu_rescan_i ||
              (key_char_valid_i &&
               ((key_char_i == 8'h52) || (key_char_i == 8'h72)))) begin
            error_q     <= 1'b0;
            job_count_q <= 8'd0;
            selected_q  <= 8'd0;
            page_q      <= 8'd0;
            detail_start <= 1'b0;
            snap_start  <= 1'b0;
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        ST_CANCEL: begin
          // Terminal state: the loader performed the flush/handover.
        end

        default: state_q <= ST_IDLE;
      endcase
    end
  end

  // ---------------------------------------------------------------------
  // BSRAM read/snapshot sequencer.  Detail reads have priority over the
  // eight-entry page snapshot.  Only one read is issued per cycle.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_state_q   <= RD_IDLE;
      rd_cnt_q     <= 4'd0;
      rd_page_q    <= 8'd0;
      rd_detail_idx_q <= 8'd0;
      list_rd_en   <= 1'b0;
      list_rd_idx  <= 8'd0;
      sel_cluster_q <= 32'd0;
      sel_size_q    <= 32'd0;
      detail_sel_q  <= 8'd0;
      detail_valid_q <= 1'b0;
      detail_pending_q <= 1'b0;
      snap_pending_q <= 1'b0;
      page_seen_q  <= 8'd0;
      vis_names_q  <= {8*88{1'b0}};
    end else begin
      list_rd_en <= 1'b0;

      // The FSM owns the one-cycle start pulses.  This block owns the
      // pending/valid flags, so no register has two drivers.
      if (detail_start) begin
        detail_pending_q <= 1'b1;
        detail_valid_q   <= 1'b0;
      end
      if (snap_start)
        snap_pending_q <= 1'b1;

      case (rd_state_q)
        RD_IDLE: begin
          if (detail_pending_q) begin
            list_rd_en      <= 1'b1;
            list_rd_idx     <= selected_q;
            rd_detail_idx_q <= selected_q;
            detail_pending_q <= 1'b0;
            rd_state_q      <= RD_DETAIL;
          end else if (snap_pending_q) begin
            list_rd_en  <= 1'b1;
            list_rd_idx <= page_q;
            rd_page_q   <= page_q;
            rd_cnt_q    <= 4'd0;
            snap_pending_q <= 1'b0;
            rd_state_q  <= RD_SNAP;
          end
        end

        RD_DETAIL: begin
          if (list_rd_valid) begin
            sel_cluster_q <= list_rd_data[119:88];
            sel_size_q    <= list_rd_data[151:120];
            detail_sel_q  <= rd_detail_idx_q;
            detail_valid_q <= 1'b1;
            rd_state_q     <= RD_IDLE;
            // A newer cursor request may have arrived during the read.
            if (detail_start) begin
              detail_pending_q <= 1'b1;
              detail_valid_q   <= 1'b0;
            end
          end
        end

        RD_SNAP: begin
          if (list_rd_valid) begin
            vis_names_q[rd_cnt_q*88 +: 88] <= list_rd_data[87:0];
            if (rd_cnt_q == 4'(PAGE_ROWS - 1)) begin
              page_seen_q <= rd_page_q;
              // If the page moved during the snapshot, re-run it.
              if (page_q != rd_page_q)
                snap_pending_q <= 1'b1;
              rd_state_q <= RD_IDLE;
            end else begin
              rd_cnt_q    <= rd_cnt_q + 4'd1;
              list_rd_en  <= 1'b1;
              list_rd_idx <= rd_page_q + 8'(rd_cnt_q) + 8'd1;
            end
          end
        end

        default: rd_state_q <= RD_IDLE;
      endcase
    end
  end

  // ---------------------------------------------------------------------
  // UART message queue and shifter.  Lines are LSB-first; the length field
  // supports MENU/SEL with 1-3 digits and the PAGE n/m line.
  // ---------------------------------------------------------------------
  always_comb begin
    msg_push = msg_req && (msg_count_q < 3'(MSG_FIFO_DEPTH));
    msg_pop  = !tx_active_q && (msg_count_q != 3'd0);
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      tx_data_o    <= 8'd0;
      tx_valid_o   <= 1'b0;
      tx_shift_q   <= 96'd0;
      tx_len_q     <= 4'd8;
      tx_idx_q     <= 4'd0;
      tx_active_q  <= 1'b0;
      tx_pending_q <= 1'b0;
      msg_wr_q     <= 2'd0;
      msg_rd_q     <= 2'd0;
      msg_count_q  <= 3'd0;
      for (int q = 0; q < MSG_FIFO_DEPTH; q = q + 1)
        msg_fifo_q[q] <= 100'd0;
    end else begin
      tx_valid_o <= 1'b0;

      if (msg_push) begin
        msg_fifo_q[msg_wr_q] <= {encode_len(msg_kind_q, msg_arg_q),
                                 encode_msg(msg_kind_q, msg_arg_q)};
        msg_wr_q <= msg_wr_q + 2'd1;
      end

      if (msg_pop) begin
        tx_shift_q   <= msg_fifo_q[msg_rd_q][95:0];
        tx_len_q     <= msg_fifo_q[msg_rd_q][99:96];
        msg_rd_q     <= msg_rd_q + 2'd1;
        tx_idx_q     <= 4'd0;
        tx_active_q  <= 1'b1;
        tx_pending_q <= 1'b0;
      end else if (tx_active_q) begin
        if (!tx_pending_q && tx_ready_i) begin
          tx_data_o    <= tx_shift_q[7:0];
          tx_valid_o   <= 1'b1;
          tx_pending_q <= 1'b1;
        end else if (tx_pending_q && !tx_ready_i) begin
          tx_shift_q   <= {8'h00, tx_shift_q[95:8]};
          tx_pending_q <= 1'b0;
          if (tx_idx_q == (tx_len_q - 4'd1))
            tx_active_q <= 1'b0;
          tx_idx_q <= tx_idx_q + 4'd1;
        end
      end

      msg_count_q <= msg_count_q + (msg_push ? 3'd1 : 3'd0) -
                     (msg_pop ? 3'd1 : 3'd0);
    end
  end

endmodule

`endif  // BESM6_DUB_MENU_SV
