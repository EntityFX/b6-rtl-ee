  // -------------------------------------------------------------------------
  // IRQ pending block.  A rising edge latches pending even while masked.
  // Acknowledge clears the highest visible pending bit; a pending-register
  // write-one clears selected bits.  A new edge in the same cycle wins.
  // -------------------------------------------------------------------------
  logic       irq_ack_c;
  logic [7:0] irq_w1c_c;
  logic [7:0] irq_clear_c;

  assign irq_ack_c = csr_we_c && (sel_c == SEL_IRQ) &&
                     (off_c == IRQ_ACK) && be_i[0] && wdata_i[0];
  assign irq_w1c_c = (csr_we_c && (sel_c == SEL_IRQ) &&
                      (off_c == IRQ_PENDING) && be_i[0]) ? wdata_i[7:0]
                                                         : 8'd0;
  assign irq_clear_c = irq_w1c_c |
                       (irq_ack_c ? (8'b0000_0001 << irq_index_c) : 8'd0);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      irq_prev_q    <= 8'd0;
      irq_pending_q <= 8'd0;
    end else begin
      irq_prev_q    <= irq_src_i;
      irq_pending_q <= (irq_pending_q & ~irq_clear_c) |
                       (irq_src_i & ~irq_prev_q);
    end
  end

