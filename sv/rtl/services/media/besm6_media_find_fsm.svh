        ST_E57_FIND_SCAN: begin
          if (find_scan_go_q && !scan_busy_q) begin
            find_scan_go_q <= 1'b0;
            find_scan_active_q <= 1'b1;
          end
          if (find_scan_active_q && scan_done_q) begin
            a_q         <= {42'd0, find_unit_mask(unit_valid_q, unit_findable_q,
                                                  unit_seq_q, unit_indexed_q,
                                                  scan_mask_q)};
            result_we_q <= 1'b1;
            find_scan_go_q <= 1'b0;
            find_scan_active_q <= 1'b0;
            state_q     <= ST_DONE;
          end
        end
