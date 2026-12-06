          S_PUT: begin
            if (position >= 8'd128) begin
              // E64PutChar: position >= E64_LINE_WIDTH -> E64EmitLine() first,
              // then retry the same character on the fresh line.
              flush_resume <= S_PUT;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else if (pending_ch == G_SPACE) begin
              position <= position + 8'd1;
              state    <= put_cont;
            end else if (line_dirty && !overprint) begin
              // A completed line is pending: E64EmitLine(), then restore the
              // saved position and write the new character there.
              put_save     <= position;
              flush_resume <= S_PUT_REST;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else if (overprint && (lbuf[position[6:0]] != G_SPACE)) begin
              // Overprint on an occupied cell: E64FlushLine(); output("\\");
              // the cursor and the overprint flag survive the flush.
              flush_resume <= S_PUT_BS;
              flush_keep   <= 1'b1;
              state        <= S_FLUSH_SEP;
            end else begin
              lbuf[position[6:0]] <= pending_ch;
              if (({1'b0, position[6:0]} + 8'd1) > line_high_q)
                line_high_q <= {1'b0, position[6:0]} + 8'd1;
              position <= position + 8'd1;
              state    <= put_cont;
            end
          end

          S_PUT_REST: begin
            lbuf[put_save[6:0]] <= pending_ch;
            if (({1'b0, put_save[6:0]} + 8'd1) > line_high_q)
              line_high_q <= {1'b0, put_save[6:0]} + 8'd1;
            position <= put_save + 8'd1;
            state    <= put_cont;
          end

          S_PUT_BS: begin
            // _output("\\") bypasses the GOST codec in C#; the raw stream
            // carries the ASCII backslash byte here.
            char_o    <= 8'h5C;
            char_we_o <= 1'b1;
            lbuf[position[6:0]] <= pending_ch;
            if (({1'b0, position[6:0]} + 8'd1) > line_high_q)
              line_high_q <= {1'b0, position[6:0]} + 8'd1;
            position  <= position + 8'd1;
            state     <= put_cont;
          end

          S_CR2: begin
            // Second E64EmitLine() of the CR/NEWLINE handler.
            flush_resume <= S_DS_FETCH;
            flush_keep   <= 1'b0;
            state        <= S_FLUSH_SEP;
          end

          S_FLUSH_SEP: begin
            if (skip_lines > 0) begin
              char_o    <= 8'hFE;
              char_we_o <= 1'b1;
              skip_lines <= skip_lines - 1;
            end else if (skip_lines < 0) begin
              char_o    <= 8'hFD;
              char_we_o <= 1'b1;
              skip_lines <= 0;
            end else begin
              fl_limit <= line_high_q;
              fl_idx   <= 8'd0;
              state    <= S_FLUSH_CH;
            end
          end

          S_FLUSH_CH: begin
            if (fl_idx < fl_limit) begin
              char_o    <= lbuf[fl_idx[6:0]];
              char_we_o <= 1'b1;
              fl_idx    <= fl_idx + 8'd1;
            end else begin
              state <= S_FLUSH_END;
            end
          end

          S_FLUSH_END: begin
            for (int i = 0; i < 128; i = i + 1)
              lbuf[i] <= G_SPACE;
            line_high_q <= 8'd0;
            skip_lines <= 1;
            if (fl_limit != 8'd0)
              line_count <= line_count + 1;
            if (!flush_keep) begin
              position   <= 8'd0;
              overprint  <= 1'b0;
              line_dirty <= 1'b0;
            end
            state <= flush_resume;
          end

          S_FINAL: begin
            if (line_dirty) begin
              flush_resume <= S_FINAL2;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else begin
              state <= S_FINAL2;
            end
          end

          S_FINAL2: begin
            if (line_count > 0) begin
              char_o    <= 8'hFE;
              char_we_o <= 1'b1;
              line_count <= 0;
              // A machine-stop flush ends the record stream.  A mid-run E71
              // _finishPrint() resume keeps the separator debt C# leaves for
              // the next *64 record, producing the same blank line.
              skip_lines <= (fn_req && fn_resume_q) ? 32'd1 : 32'd0;
              state     <= S_FINAL_NL;
            end else begin
              if (fn_req && fn_resume_q)
                skip_lines <= 32'd1;
              state <= S_DONE;
            end
          end

          S_FINAL_NL: begin
            state <= S_DONE;
          end
