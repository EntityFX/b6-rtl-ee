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
