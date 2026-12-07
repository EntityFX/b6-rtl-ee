          S_NP2: begin
            // C#: E64PutChar(G_SPACE) runs BEFORE _e64SkipLines = -1, so a
            // full-line emit inside the put still uses the previous separator.
            pending_ch <= G_SPACE;
            put_cont   <= S_NP3;
            state      <= S_PUT;
          end

          S_NP3: begin
            skip_lines <= -1;
            state      <= S_DS_FETCH;
          end

          S_GREP: begin
            if (g_rep == 8'd0) begin
              state <= S_DS_FETCH;
            end else if (position >= 8'd128) begin
              flush_resume <= S_GREP;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else if (g_space_only &&
                         (lbuf[position[6:0]] != G_SPACE)) begin
              // EOLN/REPEAT: an occupied cell is not overwritten, the cursor
              // only advances.
              position <= position + 8'd1;
              state    <= S_GREPD;
            end else begin
              pending_ch <= g_last;
              put_cont   <= S_GREPD;
              state      <= S_PUT;
            end
          end

          S_GREPD: begin
            g_rep <= g_rep - 8'd1;
            if (g_rep <= 8'd1)
              state <= S_DS_FETCH;
            else
              state <= S_GREP;
          end

          // ── numeric formats ───────────────────────────────────────────
          S_NUM_FETCH: begin
            if (data_ptr == 15'd0) begin
              state <= S_AFTER;
            end else if (end_addr != 15'd0 &&
                         data_ptr == ((end_addr + 15'd1) & 15'h7FFF)) begin
              state <= S_AFTER;
            end else begin
              mem_addr_r <= data_ptr;
              mem_ret    <= S_NUM_HAVE;
              state      <= S_MREQ;
            end
          end

          S_NUM_HAVE: begin
            num_word <= cur_word;
            data_ptr <= (data_ptr + 15'd1) & 15'h7FFF;
            state    <= S_NUM_SETUP;
          end

          S_NUM_SETUP: begin
            if (num_mode == 2'd2) begin
              num_left <= 7'd23;
              num_idx  <= 5'd0;
              state    <= S_NUM_EMIT;
            end else if (num_mode == 2'd0) begin
              w64      <= ({16'd0, num_word} << (64 - num_digits * 3));
              num_left <= num_digits;
              state    <= S_NUM_EMIT;
            end else if (num_mode == 2'd1) begin
              w64      <= ({16'd0, num_word} << (64 - num_digits * 4));
              num_left <= num_digits;
              state    <= S_NUM_EMIT;
            end else begin
              // Real format (3/11).  v == 0 and the 0x010000000000
              // representation produce all-zero digits; the historical code
              // skips the whole normalizer for those two words.
              real_dcount <= num_digits[4:0] - 5'd4;
              real_idx    <= 6'd0;
              num_left    <= num_digits + 7'd2;
              if (num_word == 48'd0 || num_word == 48'h010000000000) begin
                real_neg  <= num_word[40] && (num_word != 48'd0);
                real_exp  <= 8'sd0;
                real_bcd  <= 80'd0;
                real_base <= 5'd0;
                state     <= S_NUM_EMIT;
              end else begin
                real_neg <= num_word[40];
                // v depends only on num_word, so register it once here.  The
                // exponent search below compares the registered value.
                real_v_q <= real_v_c;
                calc_a   <= P20_160;
                calc_i   <= -8'sd20;
                calc_de  <= -8'sd20;
                state    <= S_REAL_EXP;
              end
            end
          end

          // ---- sequential real-number engine --------------------------------
          S_REAL_EXP: begin
            // Stage 1: compare v and calc_a in four 40-bit chunks, in
            // parallel.  The registered gt/eq pairs are combined next cycle.
            real_ge_gt_q <= real_ge_gt_c;
            real_ge_eq_q <= real_ge_eq_c;
            state        <= S_REAL_EXP2;
          end

          S_REAL_EXP2: begin
            // Stage 2: de = largest i in [-20,19] with v >= P20*10^(i+20).
            // real_v_ge_c is the lexicographic combine of the registered
            // chunk compares (high chunk first, lower chunks only on equal).
            if (real_v_ge_c)
              calc_de <= calc_i;
            if (calc_i == 8'sd19) begin
              // calc_a is not used after the exponent search; skip the last
              // multiply and go straight to the k selection.
              state <= S_REAL_K;
            end else begin
              calc_i <= calc_i + 8'sd1;
              mul_return_mul_q <= 1'b0;
              state <= S_REAL_M10C0;
            end
          end

          S_REAL_M10C0: begin
            // Low 40 bits of a*10; register the 4-bit carry upward.
            mul_r0_q    <= mul_c0_44_c[39:0];
            mul_carry_q <= mul_c0_44_c[43:40];
            state       <= S_REAL_M10C1;
          end

          S_REAL_M10C1: begin
            mul_r1_q    <= mul_c1_44_c[39:0];
            mul_carry_q <= mul_c1_44_c[43:40];
            state       <= S_REAL_M10C2;
          end

          S_REAL_M10C2: begin
            mul_r2_q    <= mul_c2_44_c[39:0];
            mul_carry_q <= mul_c2_44_c[43:40];
            state       <= S_REAL_M10C3;
          end

          S_REAL_M10C3: begin
            // Top 40 bits; 160-bit overflow is discarded exactly like the
            // original 160-bit add.
            calc_a <= {mul_c3_44_c[39:0], mul_r2_q, mul_r1_q, mul_r0_q};
            state  <= mul_return_mul_q ? S_REAL_MUL : S_REAL_EXP;
          end

          S_REAL_K: begin
            real_exp <= calc_de + 8'sd1;
            if ($signed({1'b0, num_digits}) - 8'sd5 - calc_de >= 0) begin
              // k >= 0: multiply v by 10^k, then round p/2^96.
              calc_neg_k <= 1'b0;
              calc_m     <= 7'($signed({1'b0, num_digits}) - 8'sd5 - calc_de);
              calc_base  <= 6'd0;
              calc_a     <= real_v_q;
              state      <= S_REAL_MUL;
            end else begin
              // k < 0: w = v>>96; drop m=-k low decimal digits of w.
              calc_neg_k <= 1'b1;
              calc_base  <= 6'(8'sd5 - $signed({1'b0, num_digits}) + calc_de);
              bcd_in     <= 80'd0;
              bcd_shift  <= real_v_q[159:96];
              bcd_cnt    <= 6'd0;
              state      <= S_REAL_BCD;
            end
          end

          S_REAL_MUL: begin
            if (calc_m == 7'd0) begin
              // q = round(p / 2^96); p < 2^160 so q fits in 64 bits.
              state <= S_REAL_Q0;
            end else begin
              calc_m <= calc_m - 7'd1;
              mul_return_mul_q <= 1'b1;
              state <= S_REAL_M10C0;
            end
          end

          S_REAL_Q0: begin
            // Low 32 bits of q and the carry into the high half.
            real_q_lo_q    <= real_q_lo33_c[31:0];
            real_q_carry_q <= real_q_lo33_c[32];
            state          <= S_REAL_Q1;
          end

          S_REAL_Q1: begin
            // High 32 bits of q; the 65th bit (carry out) is discarded, as in
            // the original 64-bit truncation.
            bcd_in    <= 80'd0;
            bcd_shift <= {real_q_hi33_c[31:0], real_q_lo_q};
            bcd_cnt   <= 6'd0;
            state     <= S_REAL_BCD;
          end

          S_REAL_BCD: begin
            // Shared double-dabble: 64 input bits -> 20 BCD digits.
            bcd_in    <= (bcd_add3(bcd_in) << 1) | {79'd0, bcd_shift[63]};
            bcd_shift <= {bcd_shift[62:0], 1'b0};
            if (bcd_cnt == 6'd63)
              state <= S_REAL_RND0;
            else
              bcd_cnt <= bcd_cnt + 6'd1;
          end

          S_REAL_RND0: begin
            // Low 5 decimal digits of the round-up; register their carry.
            real_bcd[19:0] <= bcd_r0_round_c[19:0];
            bcd_carry_q    <= bcd_r0_round_c[20];
            state          <= S_REAL_RND1;
          end

          S_REAL_RND1: begin
            real_bcd[39:20] <= bcd_r1_round_c[19:0];
            bcd_carry_q     <= bcd_r1_round_c[20];
            state           <= S_REAL_RND2;
          end

          S_REAL_RND2: begin
            real_bcd[59:40] <= bcd_r2_round_c[19:0];
            bcd_carry_q     <= bcd_r2_round_c[20];
            state           <= S_REAL_RND3;
          end

          S_REAL_RND3: begin
            // Top 5 digits; real_bcd is now the finished BCD word read by
            // bcd_high() in S_REAL_FIN.
            real_bcd[79:60] <= bcd_r3_round_c[19:0];
            state           <= S_REAL_FIN;
          end

          S_REAL_FIN: begin
            // bcd_hi is the combinational leading-digit result of real_bcd
            // (the registered round-up result from S_REAL_RND3).
            if (bcd_hi[5] && ({1'b0, bcd_hi[4:0]} >= real_thresh)) begin
              // d >= 10^(digits-4): drop the lowest digit, bump exponent.
              real_base <= calc_base[4:0] + 5'd1;
              real_exp  <= real_exp + 8'sd1;
            end else begin
              real_base <= calc_base[4:0];
            end
            state <= S_NUM_EMIT;
          end

          S_NUM_EMIT: begin
            if (num_left == 7'd0) begin
              state <= S_NUM_ADV;
            end else begin
              num_left <= num_left - 7'd1;
              put_cont <= S_NUM_EMIT;
              if (num_mode == 2'd0) begin
                pending_ch <= {5'd0, w64[63:61]};
                w64        <= w64 << 3;
              end else if (num_mode == 2'd1) begin
                pending_ch <= (w64[63:60] < 4'd10) ? {4'd0, w64[63:60]}
                                                   : (8'h20 + {4'd0, w64[63:60]} - 8'd10);
                w64        <= w64 << 4;
              end else if (num_mode == 2'd2) begin
                if (num_idx == 5'd11) begin
                  pending_ch <= G_SPACE;
                end else if (num_idx < 5'd11) begin
                  pending_ch <= instr_char(num_word[47:24], num_idx);
                end else begin
                  pending_ch <= instr_char(num_word[23:0], num_idx - 5'd12);
                end
                num_idx <= num_idx + 5'd1;
              end else begin
                // real number: space, sign, digits, ⏨, exponent
                if (real_idx == 6'd0) begin
                  pending_ch <= G_SPACE;
                end else if (real_idx == 6'd1) begin
                  pending_ch <= real_neg ? 8'h0B : 8'h0A;
                end else if (real_idx < (2 + real_dcount)) begin
                  pending_ch <= {4'd0, bcd_digit(real_bcd, real_emit_idx)};
                end else if (real_idx == (2 + real_dcount)) begin
                  pending_ch <= 8'h10;
                end else if (real_idx == (3 + real_dcount)) begin
                  pending_ch <= (real_exp >= 0) ? 8'h0A : 8'h0B;
                end else if (real_idx == (4 + real_dcount)) begin
                  pending_ch <= 8'((real_abs_c / 10) % 10);
                end else begin
                  pending_ch <= 8'(real_abs_c % 10);
                end
                real_idx <= real_idx + 6'd1;
              end
              state <= S_PUT;
            end
          end

          S_NUM_ADV: begin
            if (rep_cnt == 7'd0) begin
              if (num_mode == 2'd0) begin
                state <= S_AFTER;
              end else if (end_addr != 15'd0 && data_ptr <= end_addr) begin
                rep_cnt       <= 7'd1;
                flush_resume  <= S_NUM_FETCH;
                flush_keep    <= 1'b0;
                state         <= S_FLUSH_SEP;
              end else begin
                state <= S_AFTER;
              end
            end else begin
              rep_cnt <= rep_cnt - 7'd1;
              if (num_mode == 2'd2) begin
                if (width > 7'd23)
                  position <= position + (width - 7'd23);
              end else if (num_mode == 2'd3) begin
                if (width > (num_digits + 7'd2))
                  position <= position + (width - num_digits - 7'd2);
              end else if (width > num_digits) begin
                position <= position + (width - num_digits);
              end
              state <= S_NUM_FETCH;
            end
          end
