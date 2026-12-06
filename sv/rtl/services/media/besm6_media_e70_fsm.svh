        ST_E70_CHK: begin
          // Hosted C# treats disk seeks as non-data no-ops, before checking
          // the mounted image or zone.  This is not a physical seek model.
          if ((ctrl_unit >= 6'd24) && (ctrl_unit < 6'd56) && ctrl_seek) begin
            state_q <= ST_DONE;
          end else if (c_disk && (c_unit >= DISK_BASE) &&
                       (c_unit <= DISK_LAST) &&
                       !unit_valid_q[c_unit[4:0] - DISK_BASE[4:0]]) begin
            // C# HostedStorageService.Transfers: an unmounted disk is lazily
            // mounted with MountTape(0, unit), which creates an empty
            // read-only 288-zone image.  Bind it to the lowest free catalog
            // slot; if no slot is free this is an explicit failure.
            if (media_config_we_i) begin
              // Configuration owns the attachment edge; retry next cycle.
            end else if (free_slot_found) begin
              e70_auto_unit_q <= c_unit;
              e70_auto_slot_q <= free_slot_comb;
              state_q         <= ST_E70_AMT;
            end else begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end
          end else if (!c_valid) begin
            fail_unsup_q <= c_unsup;
            state_q      <= ST_FAIL;
          end else if (c_e70_drop) begin
            // C# WriteFromMemory returns without touching a read-only,
            // out-of-range or lazy-zero image: accept the instruction and
            // write nothing.
            state_q <= ST_DONE;
          end else begin
            e70_count_q   <= c_count;
            mem_base_q    <= c_mem_base;
            media_off_q   <= c_media_base;
            e70_is_read_q <= c_is_read;
            e70_zero_q    <= c_e70_zero;
            e70_phase_q   <= 1'b0;
            index_q       <= 11'd0;
            state_q       <= ST_E70;
          end
        end

        ST_E70_AMT: begin
          // p_attach commits the lazy bind on this edge; the indexed mask is
          // rebuilt in the background, then the control word is re-evaluated.
          if (mount_ev)
            state_q <= rb_required ? ST_E70_RB_WAIT : ST_E70_CHK;
        end

        ST_E70_RB_WAIT: begin
          if (!rb_busy_q)
            state_q <= ST_E70_CHK;
        end

        ST_E70: begin
          if (e70_is_read_q) begin
            if (e70_zero_q) begin
              if (mem_ready_i) begin
                if (index_q + 11'd1 == e70_count_q)
                  state_q <= ST_DONE;
                else
                  index_q <= index_q + 11'd1;
              end
            end else if (!e70_phase_q) begin
              // media -> memory: read the external media word first.
              if (mem_rd_ready_i) begin
                if (mem_rd_error_i) begin
                  fail_unsup_q <= 1'b0;
                  state_q      <= ST_FAIL;
                end else begin
                  media_rd_word_q <= mem_rd_rdata_i;
                  e70_phase_q     <= 1'b1;
                end
              end
            end else if (mem_ready_i) begin
              // Publish the captured media word to service memory.
              e70_phase_q <= 1'b0;
              if (index_q + 11'd1 == e70_count_q)
                state_q <= ST_DONE;
              else
                index_q <= index_q + 11'd1;
            end
          end else if (!e70_phase_q) begin
            // memory -> media: capture the service memory word first.
            if (mem_ready_i) begin
              word_q      <= mem_rdata_i;
              e70_phase_q <= 1'b1;
            end
          end else if (mem_wr_ready_i) begin
            if (mem_wr_error_i) begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              e70_phase_q <= 1'b0;
              if (index_q + 11'd1 == e70_count_q)
                state_q <= ST_DONE;
              else
                index_q <= index_q + 11'd1;
            end
          end
        end
