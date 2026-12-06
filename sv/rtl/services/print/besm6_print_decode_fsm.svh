          S_IDLE: begin
            if (finish_now_i) begin
              // Machine-stop E64Finish without a *64 call.  S_FINAL emits the
              // pending dirty line (through the skip/separator path) and
              // S_FINAL2 adds the trailing record marker, exactly like the
              // finish_i = 1 tail of a call.  start_i wins if both coincide:
              // a stop pulse must follow the last call, not pre-empt it.
              fn_req <= 1'b1;
              fn_resume_q <= finish_resume_i;
              state  <= S_FINAL;
            end else if (start_i) begin
              if (opcode_i != C_S64) begin
                unsupported_o <= 1'b1;
                state <= S_IDLE;
              end else begin
                ctl_base <= (m14_i != 15'd0) ? m14_i : ea_i;
                mem_addr_r <= (m14_i != 15'd0) ? m14_i : ea_i;
                mem_ret <= S_PTR_DEC;
                // skip_lines / line_count belong to the print lifecycle, not
                // to a single *64 call: they survive across calls and are
                // reset by clear_i or by E64Finish (see S_FINAL2).
                state   <= S_MREQ;
              end
            end
          end

          S_MREQ: begin
            mem_req_o  <= 1'b1;
            mem_addr_o <= mem_addr_r;
            state      <= S_MWAIT;
          end

          S_MWAIT: begin
            if (mem_ready_i) begin
              cur_word  <= mem_rdata_i;
              mem_req_o <= 1'b0;
              state     <= mem_ret;
            end else begin
              mem_req_o <= 1'b1;
            end
          end

          S_PTR_DEC: begin
            ptr_word  <= cur_word;
            start_reg <= cur_word[47:44];
            start_addr<= cur_word[38:24];
            end_reg   <= cur_word[23:20];
            end_addr  <= cur_word[14:0];
            flags     <= cur_word[43:39];
            if (ptr_start_addr == 15'd0) begin
              unsupported_o <= 1'b1;
              state <= S_IDLE;
            end else begin
              data_ptr <= ptr_start_addr;
              end_addr <= (ptr_end_addr <= ptr_start_addr) ? 15'd0
                                                           : ptr_end_addr;
              if (cur_word[42]) begin
                // Dubna raw mode (flags & 010).
                ds_mode      <= DSM_DUB;
                ds_word_addr <= ptr_start_addr;
                ds_idx       <= 3'd0;
                ds_valid     <= 1'b0;
                g_last       <= G_SPACE;
                g_param      <= 2'd0;
                state        <= S_DS_FETCH;
              end else begin
                ctl_addr   <= ctl_base + 15'd1;
                mem_addr_r <= ctl_base + 15'd1;
                mem_ret    <= S_INFO_DEC;
                state      <= S_MREQ;
              end
            end
          end

          S_INFO_DEC: begin
            info_word   <= cur_word;
            fmt         <= {3'd0, cur_word[47:44]};
            offset      <= cur_word[42:36];
            digits      <= cur_word[30:24];
            finish_bit  <= cur_word[23];
            skip_field  <= cur_word[22:20];
            width       <= cur_word[18:12];
            rep_cnt      <= cur_word[6:0];
            position    <= {1'b0, cur_word[42:36]};
            prev_ptr      <= data_ptr;
            case (cur_word[47:44])
              4'd0, 4'd8: begin
                ds_mode      <= DSM_GOST;
                ds_word_addr <= data_ptr;
                ds_idx       <= 3'd0;
                ds_valid     <= 1'b0;
                g_last       <= G_SPACE;
                g_param      <= 2'd0;
                state        <= S_DS_FETCH;
              end
              4'd1, 4'd5, 4'd9, 4'd13: begin
                num_mode    <= 2'd2;
                num_digits  <= 7'd23;
                state       <= S_NUM_FETCH;
              end
              4'd2, 4'd10: begin
                num_mode    <= 2'd0;
                num_digits  <= (cur_word[30:24] > 16) ? 16 : cur_word[30:24];
                state       <= S_NUM_FETCH;
              end
              4'd3, 4'd11: begin
`ifdef BESM6_PRINT_NO_REAL
                // Reduced print build: the 192-bit decimal real formatter is
                // not synthesized.  Real formats (3/11) are an explicit
                // unsupported trap instead of silent wrong text.
                unsupported_o <= 1'b1;
                state <= S_IDLE;
`else
                num_mode   <= 2'd3;
                num_digits <= (cur_word[30:24] < 4) ? 4 :
                              ((cur_word[30:24] > 20) ? 20 : cur_word[30:24]);
                state      <= S_NUM_FETCH;
`endif
              end
              4'd4, 4'd12: begin
                ds_mode      <= DSM_ITM;
                ds_word_addr <= data_ptr;
                ds_idx       <= 3'd0;
                ds_valid     <= 1'b0;
                g_last       <= G_SPACE;
                g_param      <= 2'd0;
                state        <= S_DS_FETCH;
              end
              4'd6, 4'd7, 4'd14, 4'd15: begin
                num_mode    <= 2'd1;
                num_digits  <= (cur_word[30:24] > 12) ? 12 : cur_word[30:24];
                state       <= S_NUM_FETCH;
              end
              default: begin
                unsupported_o <= 1'b1;
                state <= S_IDLE;
              end
            endcase
          end
