        ST_E57_SO_INIT: begin
          file_addr_q <= info_addr_q;
          state_q     <= ST_E57_SO_READ;
        end

        ST_E57_SO_READ: begin
          if (mem_ready_i) begin
            if (mem_rdata_i == 48'd0) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else if (file_count_q == 7'(E57_FS_MAX - 1)) begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else if ((mem_rdata_i[41:36] < DISK_BASE) ||
                         (mem_rdata_i[41:36] > DISK_LAST)) begin
              fail_unsup_q <= 1'b1;
              state_q      <= ST_FAIL;
            end else if ((mem_rdata_i[4:0] != 5'd0) &&
                         ({9'd0, mem_rdata_i[4:0]} * 14'd32 > DISK_ZONES)) begin
              // C# allocates an arbitrarily large scratch image; the dense
              // model only has 288 zones, so an oversized request is an
              // explicit blocker instead of a silently truncated mount.
              fail_unsup_q <= 1'b1;
              state_q      <= ST_FAIL;
            end else begin
              file_unit_q    <= mem_rdata_i[41:36];
              // C# ScratchMount(unit, size * 32) with Math.Max(1, zones).
              file_zones_q   <= (mem_rdata_i[4:0] == 5'd0) ? 14'd1
                              : ({9'd0, mem_rdata_i[4:0]} * 14'd32);
              file_timeout_q <= 8'd0;
              state_q        <= ST_E57_SO_CAT;
            end
          end
        end
