        ST_E57_FS_INIT: begin
          if (mem_ready_i) begin
            file_disc_q <= mem_rdata_i;
            file_addr_q <= (info_addr_q + 15'd1) & 15'h7FFF;
            state_q     <= ST_E57_FS_ITEM;
          end
        end

        ST_E57_FS_ITEM: begin
          if (mem_ready_i) begin
            if (mem_rdata_i == E57_LIST_END) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else if (file_count_q == 7'(E57_FS_MAX - 1)) begin
              // No terminator within the bounded list walk: explicit trap.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              file_addr_q <= (file_addr_q + 15'd1) & 15'h7FFF;
              state_q     <= ST_E57_FS_NAME;
            end
          end
        end

        ST_E57_FS_NAME: begin
          if (mem_ready_i) begin
            file_name_q <= mem_rdata_i;
            file_addr_q <= (file_addr_q + 15'd1) & 15'h7FFF;
            state_q     <= ST_E57_FS_REPLY;
          end
        end

        ST_E57_FS_REPLY: begin
          if (mem_ready_i) begin
            file_reply_q   <= mem_rdata_i;
            file_write_q   <= mem_rdata_i[29];
            file_timeout_q <= 8'd0;
            state_q        <= ST_E57_FS_CAT;
          end
        end

        ST_E57_FS_CAT: begin
          if (file_ack_i) begin
            // fs_reply_new carries the catalog index and the C# 0/8/16 code.
            file_reply_q <= fs_reply_new;
            state_q      <= ST_E57_FS_WR;
          end else if (file_timeout_q == 8'hFF) begin
            // Missing/unresponsive file catalog: explicit trap.
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            file_timeout_q <= file_timeout_q + 8'd1;
          end
        end

        ST_E57_FS_WR: begin
          if (mem_ready_i) begin
            file_count_q <= file_count_q + 7'd1;
            // file_addr_q is addr+2 (the reply); the next record is addr+4.
            file_addr_q  <= (file_addr_q + 15'd2) & 15'h7FFF;
            state_q      <= ST_E57_FS_ITEM;
          end
        end

        // -- E57 0o77777 FILE_OPEN -------------------------------------------
        ST_E57_FO_INIT: begin
          file_addr_q <= (info_addr_q + 15'd1) & 15'h7FFF;
          state_q     <= ST_E57_FO_READ;
        end

        ST_E57_FO_READ: begin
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
              // C# FileMount throws for units outside 24..55; both sides are
              // explicit refusals.
              fail_unsup_q <= 1'b1;
              state_q      <= ST_FAIL;
            end else begin
              file_item_q    <= mem_rdata_i;
              file_index_q   <= mem_rdata_i[28:0];
              file_write_q   <= mem_rdata_i[29];
              file_unit_q    <= mem_rdata_i[41:36];
              file_timeout_q <= 8'd0;
              state_q        <= ST_E57_FO_CAT;
            end
          end
        end

        ST_E57_FO_CAT: if (!media_config_we_i) begin
          if (file_ack_i) begin
            if (file_error_i == 6'd0) begin
              // A catalog success is only representable if it also nominates
              // an in-range dense slot and a sane zone bound, and if the unit
              // is not already mounted.  Otherwise this is an explicit trap,
              // not a fake success.
              if (!file_slot_in_range || !file_unit_in_bank ||
                  !file_slot_policy_ok ||
                  (file_slot_zones_i == 9'd0) ||
                  (file_slot_zones_i > DISK_ZONES_W) ||
                  unit_valid_q[file_unit_idx]) begin
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end else begin
                file_item_q <= fo_item_new;
                state_q     <= ST_E57_FO_WR;
              end
            end else begin
              // C# 8 (no access) / 16 (disk busy): write the reply, no bind.
              file_item_q <= fo_item_new;
              state_q     <= ST_E57_FO_WR;
            end
          end else if (file_timeout_q == 8'hFF) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            file_timeout_q <= file_timeout_q + 8'd1;
          end
        end

        ST_E57_FO_WR: begin
          if (mem_ready_i) begin
            file_count_q <= file_count_q + 7'd1;
            file_addr_q  <= (file_addr_q + 15'd1) & 15'h7FFF;
            state_q      <= ST_E57_FO_READ;
          end
        end
