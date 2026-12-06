  // -------------------------------------------------------------------------
  // Bus-side state and control pulses.
  // -------------------------------------------------------------------------
  logic        busy_q;
  logic        req_done_q;
  logic [3:0]  periph_sel_q;
  logic        q_write_q;
  logic [23:0] q_addr_q;
  logic [47:0] q_wdata_q;
  logic [5:0]  q_be_q;
  logic [1:0]  q_size_q;
  logic [47:0] q_rd_mask_q;

  logic        width_ok_c;
  logic [47:0] wr_mask_c;
  logic        csr_field_err_c;
  logic        csr_we_c;
  logic        csr_re_c;
  logic        periph_done_c;
  logic [47:0] periph_rdata_c;

  assign width_ok_c = width_ok(size_i, be_i);
  assign wr_mask_c  = lane_mask(be_i);

  // Narrow-CSR byte-lane enforcement (see the header contract).  Reject a
  // write that selects no implemented byte lane, or that drives non-zero data
  // above the implemented field; never let such a write report success while
  // dropping the active lane data.  Zeros above the field are benign so a
  // full-word write of a fitting value keeps working.
  always_comb begin
    csr_field_err_c = 1'b0;
    if (hit_c && !is_periph_c && write_i) begin
      case (sel_c)
        SEL_UART: if (off_c == UART_BAUD)
          csr_field_err_c = !(|be_i[1:0]) ||
                            (|(wdata_i & 48'hFFFF_FFFF_0000));
        SEL_SUP: if (off_c == SUP_SVC_HI)
          csr_field_err_c = !(|be_i[3:0]) ||
                            (|(wdata_i & 48'hFFFF_0000_0000));
        SEL_MMU: if (off_c == MMU_ENTRY)
          csr_field_err_c = !(|be_i[1:0]) ||
                            (|(wdata_i & 48'hFFFF_FFFF_E000));
        default: csr_field_err_c = 1'b0;
      endcase
    end
  end

  assign csr_we_c = req_i && !busy_q && !req_done_q && hit_c &&
                    width_ok_c && write_i && !is_periph_c &&
                    !csr_field_err_c;
  assign csr_re_c = req_i && !busy_q && !req_done_q && hit_c &&
                    width_ok_c && !write_i && !is_periph_c;

  // Peripheral completion multiplexer (explicit select).
  always_comb begin
    periph_done_c  = 1'b0;
    periph_rdata_c = 48'd0;
    case (periph_sel_q)
      SEL_MATH: begin
        periph_done_c  = math_done_i;
        periph_rdata_c = math_rdata_i;
      end
      SEL_PRINT: begin
        periph_done_c  = print_done_i;
        periph_rdata_c = print_rdata_i;
      end
      SEL_MEDIA: begin
        periph_done_c  = media_done_i;
        periph_rdata_c = media_rdata_i;
      end
      SEL_UPORT: begin
        periph_done_c  = uart_done_i;
        periph_rdata_c = uart_rdata_i;
      end
      SEL_TPORT: begin
        periph_done_c  = timer_done_i;
        periph_rdata_c = timer_rdata_i;
      end
      default: begin
        periph_done_c  = 1'b0;
        periph_rdata_c = 48'd0;
      end
    endcase
  end

