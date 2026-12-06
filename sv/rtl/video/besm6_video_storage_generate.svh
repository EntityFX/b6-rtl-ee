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
