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
