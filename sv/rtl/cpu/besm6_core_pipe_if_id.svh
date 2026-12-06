    // ---------------------------------------------------------------------
    // IF/ID register.  Plan section 3.1 fields.
    // ---------------------------------------------------------------------
    logic              if_id_valid_q;
    logic [23:0]       if_id_w_q;
    logic [ADDR_W-1:0] if_id_k_q;
    logic              if_id_h_q;
    logic              if_id_fault_q;

    assign if_id_valid_o       = if_id_valid_q;
    assign if_id_w_o           = if_id_w_q;
    assign if_id_k_o           = if_id_k_q;
    assign if_id_h_o           = if_id_h_q;
    assign if_id_word_addr_o   = if_id_k_q;
    assign if_id_word_valid_o  = if_id_valid_q;
    assign if_id_fetch_fault_o = if_id_fault_q;
    assign if_id_pred_next_k_o = if_id_h_q ? (if_id_k_q + {{(ADDR_W-1){1'b0}}, 1'b1})
                                           : if_id_k_q;
    assign if_id_pred_next_h_o = ~if_id_h_q;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            if_id_valid_q <= 1'b0;
            if_id_w_q     <= 24'd0;
            if_id_k_q     <= {ADDR_W{1'b0}};
            if_id_h_q     <= 1'b0;
            if_id_fault_q <= 1'b0;
        end else if (clear_i) begin
            if_id_valid_q <= 1'b0;
            if_id_w_q     <= 24'd0;
            if_id_k_q     <= {ADDR_W{1'b0}};
            if_id_h_q     <= 1'b0;
            if_id_fault_q <= 1'b0;
        end else if (flush_all_i || hazard_flush_if_id_o) begin
            if_id_valid_q <= 1'b0;
        end else if (if_stall) begin
            // Freeze IF/ID; the same instruction is presented next cycle.
        end else if (!fifo_empty_o) begin
            if_id_valid_q <= 1'b1;
            if_id_w_q     <= fifo_half ? fifo_word[23:0] : fifo_word[47:24];
            if_id_k_q     <= fifo_word_addr;
            if_id_h_q     <= fifo_half;
            if_id_fault_q <= fifo_fault;
        end else begin
            if_id_valid_q <= 1'b0;
        end
    end

