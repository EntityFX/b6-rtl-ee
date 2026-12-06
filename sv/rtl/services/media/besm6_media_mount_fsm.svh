        ST_E57_RB_WAIT: begin
          if (!rb_busy_q)
            state_q <= ST_DONE;
        end

        ST_E57_VOL: begin
          if (mem_ready_i) begin
            if ((mem_rdata_i & E57_DISC_MASK) == E57_DISC_LOCAL ||
                (mem_rdata_i & E57_DISC_MASK) == E57_DISC_HOME ||
                (mem_rdata_i & E57_DISC_MASK) == E57_DISC_TMP) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else begin
              fail_unsup_q <= 1'b0;  // unsupported disc name: explicit trap
              state_q      <= ST_FAIL;
            end
          end
        end

        ST_E57_REIDX: if (!reidx_busy) begin
          state_q <= ST_E57_REL;
        end

        ST_E57_REL: begin
          // p_attach commits the unit clears and the rebuilt indexed mask on
          // this edge; the service then acknowledges normally.
          state_q <= ST_DONE;
        end
