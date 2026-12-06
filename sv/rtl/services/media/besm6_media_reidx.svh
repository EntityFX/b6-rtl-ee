  always_ff @(posedge clk or posedge rst) begin : p_reidx
    integer best;
    if (rst) begin
      reidx_busy   <= 1'b0;
      reidx_done   <= 1'b0;
      reidx_mask_q <= 32'd0;
      reidx_rel_q  <= 32'd0;
      reidx_acc_q  <= 32'd0;
      reidx_scan_go_q <= 1'b0;
      reidx_scan_active_q <= 1'b0;
    end else begin
      reidx_done <= 1'b0;
      if (state_q == ST_E57 && !media_config_we_i &&
          ea_q[11] && !ea_q[5]) begin
        reidx_mask_q <= release_mask(a_in_q);
        reidx_acc_q  <= unit_indexed_q & ~release_mask(a_in_q);
        reidx_rel_q  <= unit_indexed_q & release_mask(a_in_q);
        reidx_busy   <= 1'b1;
        reidx_scan_go_q <= (unit_indexed_q & release_mask(a_in_q)) != 32'd0;
        reidx_scan_active_q <= 1'b0;
      end else if (reidx_busy) begin
        if (reidx_rel_q == 32'd0) begin
          // Nothing released was indexed (e.g. FILE_OPEN/SCRATCH mounts):
          // finish without starting a scan.
          reidx_scan_go_q <= 1'b0;
          reidx_scan_active_q <= 1'b0;
          reidx_busy  <= 1'b0;
          reidx_done  <= 1'b1;
        end else begin
        if (reidx_scan_go_q && !scan_busy_q) begin
          reidx_scan_go_q <= 1'b0;
          reidx_scan_active_q <= 1'b1;
        end
        if (reidx_scan_active_q && scan_done_q) begin
          best = oldest_match_index_mask(
              unit_valid_q, unit_findable_q, unit_seq_q,
              reidx_mask_q, scan_mask_q);
          if (best >= 0)
            reidx_acc_q[best] <= 1'b1;
          reidx_scan_active_q <= 1'b0;
          if ((reidx_rel_q & ~(32'd1 << reidx_unit_i)) != 32'd0) begin
            reidx_rel_q <= reidx_rel_q & ~(32'd1 << reidx_unit_i);
            reidx_scan_go_q <= 1'b1;
          end else begin
            reidx_rel_q <= 32'd0;
            reidx_scan_go_q <= 1'b0;
            reidx_busy  <= 1'b0;
            reidx_done  <= 1'b1;
          end
        end
        end
      end
    end
  end
