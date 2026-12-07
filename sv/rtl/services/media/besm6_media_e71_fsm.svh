        ST_E71_SET: begin
          // Control word: start_reg [47:44], flags [43:39], start [38:24],
          // end_reg [23:20], end [14:0].  Both addresses are offset + M[reg],
          // matching HostedTerminalService.Operations.cs.
          if (e71_flags == 5'd4) begin
            e71_word_q  <= e71_start_abs;
            e71_end_q   <= e71_end_abs;
            e71_words_q <= 13'd0;
            // C# HostedTerminalService.E71 calls _finishPrint() before the
            // terminal write.  Flush the pending deferred *64 line first so
            // the mixed stream keeps C# order.
            e71_flush_timeout_q <= 16'd0;
            state_q     <= ST_E71_FLUSH;
          end else if (e71_flags == 5'd0) begin
            state_q <= ST_DONE;   // source-backed default: no terminal action
          end else if ((e71_flags == 5'd6) && E71_INPUT_ENABLE) begin
            // C# HostedTerminalService.E71 flags==6.  The host provider sends
            // KOI-7 bytes (including the terminating NUL); the service writes
            // one 48-bit word at a time into guest memory.
            e71_in_addr_q     <= e71_start_abs;
            e71_in_word_q     <= 48'd0;
            e71_in_idx_q      <= 3'd0;
            e71_in_bytes_q    <= 32'd0;
            e71_in_limit_q    <= e71_in_buflen;
            e71_in_overflow_q <= 1'b0;
            e71_in_final_q    <= 1'b0;
            e71_msg_idx_q     <= 1'b0;
            state_q           <= ST_E71_IN_MSG;
          end else begin
            // flags 1 (puncher), 6 with E71_INPUT_ENABLE=0, and other modes
            // are refused instead of silently succeeding.
            fail_unsup_q <= 1'b1;
            state_q      <= ST_FAIL;
          end
        end

        ST_E71_FLUSH: begin
          // Wait for the print-service E64Finish acknowledgement.  A standalone
          // media instance has ack defaulted high; a missing ack in a wired
          // system is an explicit bounded failure, never a hang.
          if (print_flush_ack_i) begin
            state_q <= ST_E71_WORD;
          end else if (e71_flush_timeout_q == 16'hFFFF) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            e71_flush_timeout_q <= e71_flush_timeout_q + 16'd1;
          end
        end

        ST_E71_WORD: begin
          if (e71_end_q != 15'd0 && e71_word_q > e71_end_q) begin
            state_q <= ST_E71_NL;
          end else if (e71_words_q >= 13'd4096) begin
            fail_unsup_q <= 1'b0;  // runaway text without NUL/end: explicit trap
            state_q      <= ST_FAIL;
          end else if (mem_ready_i) begin
            word_q <= mem_rdata_i;
            byte_q <= 3'd0;
            state_q <= ST_E71_BYTE;
          end
        end

        ST_E71_BYTE: begin
          if (e71_char == 8'd0) begin
            state_q <= ST_E71_NL;
          end else if (byte_q == 3'd5) begin
            byte_q      <= 3'd0;
            e71_word_q  <= e71_word_q + 15'd1;
            e71_words_q <= e71_words_q + 13'd1;
            state_q     <= ST_E71_WORD;
          end else begin
            byte_q <= byte_q + 3'd1;
          end
        end

        ST_E71_NL: begin
          state_q <= ST_DONE;
        end

        ST_E71_IN_MSG: begin
          // Emit '-' then CR, matching C# _output("-\r").
          if (e71_msg_idx_q) begin
            e71_msg_idx_q <= 1'b0;
            state_q       <= ST_E71_IN;
          end else begin
            e71_msg_idx_q <= 1'b1;
          end
        end

        ST_E71_IN: begin
          if (e71_in_valid) begin
            if (e71_in_data == 8'd0) begin
              // Terminating NUL: commit the final (possibly empty) word, then
              // finish.  A line that exactly filled the buffer has no NUL.
              if (!e71_in_overflow_q &&
                  (e71_in_idx_q != 3'd0 ||
                   e71_in_bytes_q < e71_in_limit_q)) begin
                e71_in_final_q <= 1'b1;
                state_q        <= ST_E71_IN_WR;
              end else begin
                state_q <= ST_DONE;
              end
            end else if (!e71_in_overflow_q &&
                         e71_in_bytes_q < e71_in_limit_q) begin
              e71_in_word_q <= e71_in_word_q |
                  (48'(e71_in_data) << (40 - e71_in_idx_q * 8));
              e71_in_bytes_q <= e71_in_bytes_q + 32'd1;
              if (e71_in_idx_q == 3'd5) begin
                e71_in_idx_q   <= 3'd0;
                e71_in_final_q <= 1'b0;
                state_q        <= ST_E71_IN_WR;
              end else begin
                e71_in_idx_q <= e71_in_idx_q + 3'd1;
              end
            end else begin
              // Buffer full: drain the rest of the line without writing.
              e71_in_overflow_q <= 1'b1;
            end
          end
        end

        ST_E71_IN_WR: begin
          if (mem_ready_i) begin
            if (e71_in_final_q) begin
              e71_in_final_q <= 1'b0;
              state_q        <= ST_DONE;
            end else begin
              e71_in_addr_q <= (e71_in_addr_q + 15'd1) & 15'h7FFF;
              e71_in_word_q <= 48'd0;
              e71_in_idx_q  <= 3'd0;
              state_q       <= ST_E71_IN;
            end
          end
        end
