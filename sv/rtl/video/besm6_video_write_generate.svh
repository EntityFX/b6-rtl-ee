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
