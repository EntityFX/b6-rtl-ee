  // -------------------------------------------------------------------------
  // Service memory multiplexer and character forwarding.
  // -------------------------------------------------------------------------
  always_comb begin
    mem_req_o   = 1'b0;
    mem_write_o = 1'b0;
    mem_addr_o  = 15'd0;
    mem_wdata_o = 48'd0;
    case (sel_q)
      SEL_MATH: begin
        if (state_q == W_WAIT) begin
          mem_req_o   = math_mem_req;
          mem_write_o = math_mem_write;
          mem_addr_o  = math_mem_addr;
          mem_wdata_o = math_mem_wdata;
        end
      end
      SEL_PRINT: begin
        if (state_q == W_WAIT) begin
          mem_req_o   = print_mem_req;
          mem_write_o = print_mem_write;
          mem_addr_o  = print_mem_addr;
          mem_wdata_o = print_mem_wdata;
        end
      end
      SEL_MEDIA: begin
        if (state_q == W_WAIT) begin
          mem_req_o   = media_mem_req;
          mem_write_o = media_mem_write;
          mem_addr_o  = media_mem_addr;
          mem_wdata_o = media_mem_wdata;
        end
      end
      default: begin
        // *67 read or *75 write in the wrapper's own system FSM.  The request
        // is held, including the write strobe, until mem_ready_i.
        if (state_q == W_MEMREQ) begin
          mem_req_o   = 1'b1;
          mem_write_o = (op_q == C_S75);
          mem_addr_o  = ea_q & 15'h7FFF;
          mem_wdata_o = a_q;
        end
      end
    endcase
  end

  always_comb begin
    char_o    = 8'd0;
    char_we_o = 1'b0;
    // A deferred E64Finish runs while the wrapper is idle after machine stop,
    // not in W_WAIT. Forward its character stream as well as normal calls.
    // During a media E71 print-flush, print owns the character stream until it
    // acknowledges; media emits nothing while it holds the flush request.
    if (print_char_we && ((state_q == W_WAIT && sel_q == SEL_PRINT) ||
                          (print_deferred_i && state_q == W_IDLE) ||
                          (state_q == W_WAIT && sel_q == SEL_MEDIA))) begin
      char_o    = print_char;
      char_we_o = 1'b1;
    end else if (state_q == W_WAIT && sel_q == SEL_MEDIA) begin
      char_o    = media_char;
      char_we_o = media_char_we;
    end
  end

