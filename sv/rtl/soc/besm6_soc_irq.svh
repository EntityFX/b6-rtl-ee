  // ---------------------------------------------------------------------
  // Interrupt controller: bridge aggregate is source 0; bridge vector base.
  // ---------------------------------------------------------------------
  besm6_irq_ctrl u_irq (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),
    .irq_src_i({7'd0, bridge_irq}),
    .irq_mask_i(irq_mask_i),
    .irq_ack_i(irq_ack_o),
    .irq_vector_base_i(bridge_irq_vector),
    .irq_o(cpu_irq),
    .irq_vector_o(cpu_irq_vector),
    .pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o)
  );

  assign irq_vector_o = cpu_irq_vector;

