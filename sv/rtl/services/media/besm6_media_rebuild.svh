  always_ff @(posedge clk or posedge rst) begin : p_rebuild
    integer best;
    if (rst) begin
      cfg_q_valid_q   <= 1'b0;
      cfg_q_unit6     <= 6'd0;
      cfg_q_idx       <= 5'd0;
      cfg_q_id        <= 48'd0;
      cfg_q_present_q <= 1'b0;
      cfg_q_writable_q<= 1'b0;
      rb_busy_q       <= 1'b0;
      rb_phase_q      <= 2'd2;
      rb_unit_q       <= 5'd0;
      rb_new_id_q     <= 48'd0;
      rb_old_id_q     <= 48'd0;
      rb_need_old_q   <= 1'b0;
      rb_scan_go_q    <= 1'b0;
      rb_scan_active_q<= 1'b0;
      rb_clear_mask_q <= 32'd0;
      rb_apply_clear_q<= 1'b0;
      rb_apply_set_q  <= 1'b0;
      rb_set_idx_q    <= 5'd0;
    end else begin
      rb_apply_clear_q<= 1'b0;
      rb_apply_set_q  <= 1'b0;

      // A configuration pulse during a scan/rebuild is queued.
      if (media_config_we_i && (rb_busy_q || scan_busy_q || reidx_busy) &&
          !cfg_q_valid_q) begin
        cfg_q_valid_q   <= 1'b1;
        cfg_q_unit6     <= media_unit_i[5:0];
        cfg_q_idx       <= media_unit_idx;
        cfg_q_id        <= media_tape_id_i;
        cfg_q_present_q <= media_present_i;
        cfg_q_writable_q<= media_writable_i;
      end

      if (mount_ev) begin
        if (cfg_from_q)
          cfg_q_valid_q <= 1'b0;
        rb_busy_q    <= 1'b1;
        rb_unit_q    <= ev_idx;
        rb_new_id_q  <= ev_id;
        rb_old_id_q  <= ev_old_id;
        rb_need_old_q<= ev_need_old;
        rb_phase_q   <= (cfg_ev && !ev_present)
                        ? (ev_need_old ? 2'd1 : 2'd2) : 2'd0;
        rb_scan_go_q <= (cfg_ev && !ev_present) ? ev_need_old : 1'b1;
        rb_scan_active_q <= 1'b0;
      end else if (rb_busy_q) begin
        if (rb_scan_go_q && !scan_busy_q) begin
          rb_scan_go_q     <= 1'b0;
          rb_scan_active_q <= 1'b1;
        end
        if (rb_scan_active_q && scan_done_q) begin
          rb_scan_active_q <= 1'b0;
          if (rb_phase_q == 2'd0) begin
            rb_clear_mask_q  <= scan_mask_q & ~(32'd1 << rb_unit_q);
            rb_apply_clear_q <= 1'b1;
            if (rb_need_old_q) begin
              rb_phase_q   <= 2'd1;
              rb_scan_go_q <= 1'b1;
            end else begin
              rb_phase_q <= 2'd2;
            end
          end else if (rb_phase_q == 2'd1) begin
            best = oldest_match_index_mask(
                unit_valid_q, unit_findable_q, unit_seq_q,
                32'd1 << rb_unit_q, scan_mask_q);
            if (best >= 0) begin
              rb_set_idx_q   <= 5'(best);
              rb_apply_set_q <= 1'b1;
            end
            rb_phase_q <= 2'd2;
          end
        end
        if (rb_phase_q == 2'd2) begin
          rb_busy_q <= 1'b0;
        end
      end
    end
  end
