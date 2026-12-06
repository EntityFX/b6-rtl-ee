          S_AFTER: begin
            if (end_addr != 15'd0 && data_ptr != 15'd0 &&
                data_ptr == prev_ptr) begin
              state <= S_CALL_END;
            end else if (finish_bit) begin
              if (end_addr != 15'd0 && data_ptr <= end_addr) begin
                // re-apply the same info entry
                mem_addr_r <= ctl_addr;
                mem_ret    <= S_INFO_DEC;
                state      <= S_MREQ;
              end else begin
                // HostedPrintService.E64Full finish block.  The skip field is
                // applied AFTER the line emit, because the emit itself resets
                // _e64SkipLines to 1.
                if (position != 8'd0) begin
                  if (!overprint && (line_dirty || (skip_field != 3'd0))) begin
                    flush_resume <= S_FIN_SKIP;
                    flush_keep   <= 1'b0;
                    state        <= S_FLUSH_SEP;
                  end else begin
                    line_dirty <= 1'b1;
                    overprint  <= 1'b0;
                    state      <= S_FIN_SKIP;
                  end
                end else begin
                  state <= S_FIN_SKIP;
                end
              end
            end else if (end_addr != 15'd0 && data_ptr > end_addr) begin
              flush_resume <= S_CALL_END;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else begin
              ctl_addr   <= ctl_addr + 15'd1;
              mem_addr_r <= ctl_addr + 15'd1;
              mem_ret    <= S_INFO_DEC;
              state      <= S_MREQ;
            end
          end

          S_FIN_SKIP: begin
            if (skip_field != 3'd0)
              skip_lines <= {29'd0, skip_field} + 32'd1;
            state <= S_CALL_END;
          end

          // End of the *64 descriptor walk.  finish_i = 1 reproduces the old
          // per-call E64Finish; finish_i = 0 ends the call like E64Full does
          // and leaves the line buffer for the next call / final finish.
          S_CALL_END: begin
            if (finish_i)
              state <= S_FINAL;
            else
              state <= S_DONE;
          end
