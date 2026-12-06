  always_ff @(posedge clk or posedge rst) begin : p_scan
    if (rst) begin
      scan_busy_q <= 1'b0;
      scan_done_q <= 1'b0;
      scan_idx_q  <= 5'd0;
      scan_id_q   <= 48'd0;
      scan_mask_q <= 32'd0;
    end else begin
      scan_done_q <= 1'b0;
      if (!scan_busy_q) begin
        if (scan_req) begin
          scan_busy_q <= 1'b1;
          scan_idx_q  <= 5'd0;
          scan_id_q   <= scan_req_id;
          scan_mask_q <= 32'd0;
        end
      end else begin
        if (id_of(unit_tape_ids_q, scan_idx_q) == scan_id_q)
          scan_mask_q[scan_idx_q] <= 1'b1;
        if (scan_idx_q == 5'd31) begin
          scan_busy_q <= 1'b0;
          scan_done_q <= 1'b1;
        end else begin
          scan_idx_q <= scan_idx_q + 5'd1;
        end
      end
    end
  end
