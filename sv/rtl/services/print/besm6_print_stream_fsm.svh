          S_DS_FETCH: begin
            if (ds_word_addr == 15'd0) begin
              data_ptr <= 15'd0;
              state    <= S_AFTER;
            end else if (end_addr != 15'd0 &&
                         ds_word_addr == ((end_addr + 15'd1) & 15'h7FFF)) begin
              data_ptr <= ds_word_addr;
              state    <= S_AFTER;
            end else if (ds_idx == 3'd0 && !ds_valid) begin
              mem_addr_r <= ds_word_addr;
              mem_ret    <= S_DS_HAVE;
              state      <= S_MREQ;
            end else begin
              state <= S_DS_PROC;
            end
          end

          S_DS_HAVE: begin
            ds_word  <= cur_word;
            ds_valid <= 1'b1;
            state    <= S_DS_FETCH;
          end

          S_DS_PROC: begin
            // cur byte = ds_word >> (40 - 8*ds_idx)
            if (ds_mode == DSM_GOST) begin
              if (g_param == 2'd1) begin
                position <= {1'b0, ds_byte[6:0]};
                g_param  <= 2'd0;
                ds_advance();
                state <= S_DS_FETCH;
              end else if (g_param == 2'd2) begin
                g_rep   <= ds_byte;
                g_param <= 2'd0;
                ds_advance();
                state <= S_GREP;
              end else begin
                g_param <= 2'd0;
                if (ds_byte == G_EOF || ds_byte == G_END_INFO ||
                    ds_byte == G_EOF99) begin
                  // BytePointer.Get() consumes the terminator before C# tests
                  // ByteIndex; even a marker in byte 0 advances to next word.
                  data_ptr <= (ds_word_addr + 15'd1) & 15'h7FFF;
                  ds_advance();
                  state <= S_AFTER;
                end else if (position >= 8'd128) begin
                  // HostedPrintService.E64Gost: at the 129th cell the line is
                  // emitted before the next byte (including control bytes) is
                  // interpreted.  Re-enter S_DS_PROC with the byte still here.
                  flush_resume <= S_DS_PROC;
                  flush_keep   <= 1'b0;
                  state        <= S_FLUSH_SEP;
                end else begin
                  case (ds_byte)
                    G_CR, G_NEWLINE: begin
                      // dirty && !overprint -> E64EmitLine(); always
                      // E64EmitLine() again, so a completed-but-unflushed
                      // line is followed by a blank record.
                      ds_advance();
                      if (line_dirty && !overprint) begin
                        flush_resume <= S_CR2;
                      end else begin
                        flush_resume <= S_DS_FETCH;
                      end
                      flush_keep <= 1'b0;
                      state      <= S_FLUSH_SEP;
                    end
                    G_NEWPAGE: begin
                      ds_advance();
                      if (line_dirty) begin
                        flush_resume <= S_NP2;
                        flush_keep   <= 1'b0;
                        state        <= S_FLUSH_SEP;
                      end else begin
                        state <= S_NP2;
                      end
                    end
                    G_NULL, G_NULL2: begin
                      ds_advance();
                      state <= S_DS_FETCH;
                    end
                    G_SET_POS, G_SET_POS2: begin
                      g_param <= 2'd1;
                      ds_advance();
                      state <= S_DS_FETCH;
                    end
                    G_EOLN, G_REPEAT: begin
                      g_param      <= 2'd2;
                      g_space_only <= 1'b1;
                      ds_advance();
                      state <= S_DS_FETCH;
                    end
                    G_OVERPR: begin
                      // C#: overprint = true; goto space case, which also
                      // resets lastCh to G_SPACE before E64PutChar.
                      overprint  <= 1'b1;
                      g_last     <= G_SPACE;
                      pending_ch <= G_SPACE;
                      put_cont   <= S_DS_FETCH;
                      ds_advance();
                      state <= S_PUT;
                    end
                    G_SPACE, G_SPACE2, G_SPACE3: begin
                      g_last     <= G_SPACE;
                      pending_ch <= G_SPACE;
                      put_cont   <= S_DS_FETCH;
                      ds_advance();
                      state <= S_PUT;
                    end
                    default: begin
                      g_last     <= ds_byte;
                      pending_ch <= ds_byte;
                      put_cont   <= S_DS_FETCH;
                      ds_advance();
                      state <= S_PUT;
                    end
                  endcase
                end
              end
            end else if (ds_mode == DSM_ITM) begin
              if (g_param == 2'd3) begin
                g_rep        <= ds_byte & 8'h0F;
                g_space_only <= 1'b0;   // ITM repeat always writes lastCh
                g_param      <= 2'd0;
                ds_advance();
                state <= S_GREP;
              end else begin
                case (ds_byte)
                  8'h60: begin
                    data_ptr <= (ds_idx != 3'd0) ? (ds_word_addr + 15'd1)
                                                 : ds_word_addr;
                    ds_advance();
                    state <= S_AFTER;
                  end
                  8'h20: begin
                    pending_ch <= G_SPACE;
                    put_cont   <= S_DS_FETCH;
                    ds_advance();
                    state <= S_PUT;
                  end
                  8'h7B: begin
                    g_param <= 2'd3;
                    ds_advance();
                    state <= S_DS_FETCH;
                  end
                  default: begin
                    g_last     <= itm_map(ds_byte);
                    pending_ch <= itm_map(ds_byte);
                    put_cont   <= S_DS_FETCH;
                    ds_advance();
                    state <= S_PUT;
                  end
                endcase
              end
            end else begin // DSM_DUB
              if (ds_byte == 8'h7E) begin
                data_ptr <= ds_word_addr;
                ds_advance();
                flush_resume <= S_AFTER;
                flush_keep   <= 1'b0;
                state        <= S_FLUSH_SEP;
              end else if (ds_byte >= 8'h80) begin
                g_rep        <= (ds_byte - 8'h7F);
                g_last       <= G_SPACE;
                g_space_only <= 1'b1;
                ds_advance();
                state <= S_GREP;
              end else if (ds_byte < 8'h60) begin
                pending_ch <= ds_byte;
                put_cont   <= S_DS_FETCH;
                ds_advance();
                state <= S_PUT;
              end else begin
                ds_advance();
                state <= S_DS_FETCH;
              end
            end
          end
