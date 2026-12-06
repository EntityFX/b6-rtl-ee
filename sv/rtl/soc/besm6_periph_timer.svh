  // -------------------------------------------------------------------------
  // Timer CSR block.  Free-running 48-bit count with compare match and a
  // sticky IRQ.  clear/ack are write-one-pulse command bits.
  // -------------------------------------------------------------------------
  logic timer_cmp_we_c;
  logic timer_enable_we_c;
  logic timer_enable_val_c;
  logic timer_clear_c;
  logic timer_ack_c;
  logic timer_match_d_q;

  assign timer_cmp_we_c = csr_we_c && (sel_c == SEL_TIM) &&
                          (off_c == TIM_COMPARE);
  assign timer_enable_we_c = csr_we_c && (sel_c == SEL_TIM) &&
                             (off_c == TIM_CONTROL) && be_i[0];
  assign timer_enable_val_c = wdata_i[0];
  assign timer_clear_c = csr_we_c && (sel_c == SEL_TIM) &&
                         (off_c == TIM_CONTROL) && be_i[0] && wdata_i[1];
  assign timer_ack_c = csr_we_c && (sel_c == SEL_TIM) &&
                       (off_c == TIM_CONTROL) && be_i[0] && wdata_i[2];

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      timer_count_q   <= 48'd0;
      timer_compare_q <= 48'hFFFF_FFFF_FFFF;
      timer_enable_q  <= 1'b0;
      timer_irq_q     <= 1'b0;
      timer_match_d_q <= 1'b0;
    end else begin
      if (timer_enable_we_c)
        timer_enable_q <= timer_enable_val_c;

      if (timer_clear_c) begin
        timer_count_q   <= 48'd0;
        timer_irq_q     <= 1'b0;
        timer_match_d_q <= 1'b0;
      end else begin
        if (timer_enable_q)
          timer_count_q <= timer_count_q + 48'd1;

        if (timer_cmp_we_c)
          timer_compare_q <= merge48(timer_compare_q, wdata_i, be_i);

        timer_match_d_q <= timer_enable_q && timer_match_c;

        if (timer_ack_c)
          timer_irq_q <= 1'b0;
        else if (timer_enable_q && timer_match_c && !timer_match_d_q)
          timer_irq_q <= 1'b1;
      end
    end
  end

