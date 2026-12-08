          M_IDLE: begin
            if (start_i) begin
              op_lat  <= opcode_i;
              ea_lat  <= ea_i;
              m14_lat <= m14_i;
              a_lat   <= a_i;
              r_lat   <= r_i;
              do_a    <= 1'b0;
              do_y    <= 1'b0;
              do_m14  <= 1'b0;
              fp_op   <= FP_SQRT;
              if (opcode_i == C_S50) begin
                if (MATH_HW_MASK[MATH_HW_VALOPS] && m14_i == 15'd7)
                  fp_op <= FP_FLOOR;
              end
              state <= M_EXEC;
            end
          end

          M_EXEC: begin
            case (op_lat)
              C_S50: begin
                if (MATH_HW_MASK[MATH_HW_SQRT] && m14_lat == 15'd0) begin
                  a_o  <= fp_result;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_TRIG] &&
                             (m14_lat == 15'd1 || m14_lat == 15'd2 ||
                              m14_lat == 15'd3 || m14_lat == 15'd4)) begin
                  if (m14_lat == 15'd1)      a_o <= b6_sin_r;
                  else if (m14_lat == 15'd2) a_o <= b6_cos_r;
                  else if (m14_lat == 15'd3) a_o <= b6_atan_r;
                  else                       a_o <= b6_asin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_LOGEXP] &&
                             (m14_lat == 15'd5 || m14_lat == 15'd6)) begin
                  if (m14_lat == 15'd5) a_o <= b6_log_r;
                  else                  a_o <= b6_exp_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_VALOPS] &&
                             m14_lat == 15'd7) begin
                  a_o  <= fp_result;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_FORMAT] &&
                             m14_lat == 15'd12) begin
                  // E50 014: text parser.
                  bp_word      <= 15'd0;
                  bp_idx       <= 3'd0;
                  parse_index  <= 48'd0;
                  word_valid   <= 1'b0;
                  p_char_mode  <= a_lat[18];
                  p_star_slash <= a_lat[16];
                  p_stage      <= PS_CLASS;
                  p_neg        <= 1'b0;
                  p_ident      <= 128'h20202020202020202020202020202020;
                  p_ident_len  <= 5'd0;
                  if (e50_src_addr != 15'd0) begin
                    bp_word <= e50_src_addr;
                    state   <= P_TOP;
                  end else begin
                    bp_word     <= saved_word;
                    bp_idx      <= saved_idx;
                    parse_index <= saved_index;
                    word_valid  <= 1'b0;
                    if (saved_word == 15'd0) begin
                      m14_o  <= 15'd0;
                      do_m14 <= 1'b1;
                      a_o    <= 48'd0;
                      do_a   <= 1'b1;
                      state  <= M_DONE;
                    end else begin
                      state <= P_TOP;
                    end
                  end
                end else if (MATH_HW_MASK[MATH_HW_FORMAT] &&
                             m14_lat == 15'd15) begin
                  // E50 017: decimal format through the BESM formatter.
                  fmt_prec  <= a_lat[18:15];
                  fmt_right <= a_lat[19];
                  fmt_width <= a_lat[43:39];
                  fmt_dest  <= e50_fmt_dst;
                  if (a_lat[43:39] == 5'd0) begin
                    m14_o  <= 15'd0;
                    do_m14 <= 1'b1;
                    a_o    <= 48'd0;
                    do_a   <= 1'b1;
                    state  <= M_DONE;
                  end else begin
                    fmt_word    <= 48'd0;
                    mem_addr_o  <= e50_fmt_src;
                    mem_write_o <= 1'b0;
                    state <= F_REQ;
                  end
                end else if (MATH_HW_MASK[MATH_HW_FORMAT] &&
                             m14_lat == 15'd54) begin
                  a_o  <= 48'd0;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_RTC] &&
                             m14_lat == 15'd55) begin
                  a_o  <= date_word_i;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_FORMAT] &&
                             m14_lat == 15'd137) begin
                  trap_o <= 1'b1;
                  state  <= M_IDLE;
                end else if (MATH_HW_MASK[MATH_HW_RTC] &&
                             (m14_lat == 15'd28735 ||
                              m14_lat == 15'd28808)) begin
                  a_o  <= time_seconds_i;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_RTC] &&
                             m14_lat == 15'd28800) begin
                  a_o  <= CONST_070200;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_RTC] &&
                             m14_lat == 15'd28812) begin
                  a_o  <= CONST_070214;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_RTC] &&
                             is_e50_noop(m14_lat)) begin
                  state <= M_DONE;
                end else begin
                  unsupported_o <= 1'b1;
                  state <= M_IDLE;
                end
              end

              C_S51, C_S52, C_S53, C_S54, C_S55, C_S56: begin
                if (MATH_HW_MASK[MATH_HW_TRIG] && op_lat == C_S51 &&
                    m14_lat == 15'd0) begin
                  a_o  <= b6_sin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_TRIG] &&
                             ((op_lat == C_S51 && m14_lat == 15'd1) ||
                              (op_lat == C_S52 && m14_lat == 15'd0))) begin
                  a_o  <= b6_cos_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_TRIG] &&
                             op_lat == C_S53 && m14_lat == 15'd0) begin
                  a_o  <= b6_atan_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_TRIG] &&
                             op_lat == C_S54 && m14_lat == 15'd0) begin
                  a_o  <= b6_asin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_LOGEXP] &&
                             op_lat == C_S55 && m14_lat == 15'd0) begin
                  a_o  <= b6_log_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (MATH_HW_MASK[MATH_HW_LOGEXP] &&
                             op_lat == C_S56 && m14_lat == 15'd0) begin
                  a_o  <= b6_exp_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else begin
                  unsupported_o <= 1'b1;
                  state <= M_IDLE;
                end
              end

              C_S64: begin
                // *64 belongs to besm6_print; never claim it here.
                unsupported_o <= 1'b1;
                state <= M_IDLE;
              end

              default: begin
                unsupported_o <= 1'b1;
                state <= M_IDLE;
              end
            endcase
          end

          M_DONE: begin
            a_we_o   <= do_a;
            y_we_o   <= do_y;
            m14_we_o <= do_m14;
            done_o   <= 1'b1;
            state    <= M_IDLE;
          end
