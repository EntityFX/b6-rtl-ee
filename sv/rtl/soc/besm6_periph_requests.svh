  // -------------------------------------------------------------------------
  // Peripheral request outputs.  The selected payload is held for the whole
  // transaction because q_* is only reloaded at start.
  // -------------------------------------------------------------------------
  logic        math_sel_c;
  logic        print_sel_c;
  logic        media_sel_c;
  logic        uport_sel_c;
  logic        tport_sel_c;

  assign math_sel_c  = busy_q && (periph_sel_q == SEL_MATH);
  assign print_sel_c = busy_q && (periph_sel_q == SEL_PRINT);
  assign media_sel_c = busy_q && (periph_sel_q == SEL_MEDIA);
  assign uport_sel_c = busy_q && (periph_sel_q == SEL_UPORT);
  assign tport_sel_c = busy_q && (periph_sel_q == SEL_TPORT);

  assign math_req_o   = math_sel_c;
  assign math_write_o = math_sel_c && q_write_q;
  assign math_addr_o  = {7'b0000000, q_addr_q[7:0]};
  assign math_wdata_o = q_wdata_q;

  assign print_req_o   = print_sel_c;
  assign print_write_o = print_sel_c && q_write_q;
  assign print_addr_o  = {7'b0000000, q_addr_q[7:0]};
  assign print_wdata_o = q_wdata_q;

  assign media_req_o   = media_sel_c;
  assign media_write_o = media_sel_c && q_write_q;
  assign media_addr_o  = {7'b0000000, q_addr_q[7:0]};
  assign media_wdata_o = q_wdata_q;

  assign uart_req_o   = uport_sel_c;
  assign uart_write_o = uport_sel_c && q_write_q;
  assign uart_addr_o  = q_addr_q[7:0];
  assign uart_wdata_o = q_wdata_q;

  assign timer_req_o   = tport_sel_c;
  assign timer_write_o = tport_sel_c && q_write_q;
  assign timer_addr_o  = q_addr_q[7:0];
  assign timer_wdata_o = q_wdata_q;

  assign periph_sel_o  = periph_sel_q;
  assign periph_busy_o = busy_q && is_periph_c;

