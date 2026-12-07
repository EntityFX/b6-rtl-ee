  // -------------------------------------------------------------------------
  // Decode (combinational) and CSR read mux.
  // -------------------------------------------------------------------------
  logic [3:0]  win_c;
  logic [7:0]  off_c;
  logic        mmio_hit_c;
  logic        hit_c;
  logic        is_periph_c;
  logic [3:0]  sel_c;
  logic [47:0] csr_rdata_c;

  assign win_c = addr_i[11:8];
  assign off_c = addr_i[7:0];
  assign mmio_hit_c = (addr_i[23:12] == 12'hFF0);
  assign is_periph_c = (sel_c >= SEL_MATH) && (sel_c <= SEL_TPORT);

  // Timer/UART live values used by the read mux.
  logic        timer_match_c;
  logic [47:0] timer_count_q;
  logic [47:0] timer_compare_q;
  logic        timer_enable_q;
  logic        timer_irq_q;
  logic [15:0] uart_baud_q;
  logic [7:0]  uart_tx_q;
  logic [7:0]  uart_rx_q;
  logic        uart_tx_busy_q;
  logic [15:0] uart_tx_cnt_q;
  logic        uart_rx_valid_q;
  logic        uart_frame_error_q;

  assign timer_match_c = (timer_count_q == timer_compare_q);

  // Supervisor/fault/IRQ/MMU/debug state.
  logic        sup_priv_q;
  logic        sup_profile_q;
  logic [79:0] sup_service_q;
  logic [47:0] sup_service_lo_c;
  logic [31:0] sup_service_hi_c;
  assign sup_service_lo_c = sup_service_q[47:0];
  assign sup_service_hi_c = sup_service_q[79:48];
  logic [1:0]  fault_index_q;
  logic [47:0] fault_log_q [0:3];
  logic [2:0]  fault_count_q;
  logic        fault_ovf_q;
  logic [3:0]  fault_last_code_q;
  logic [7:0]  fault_seq_q;
  logic [1:0]  fault_wr_q;

  logic [7:0]  irq_mask_q;
  logic [7:0]  irq_pending_q;
  logic [8:0]  irq_vector_base_q;
  logic [7:0]  irq_prev_q;

  logic [5:0]  mmu_index_q;
  logic [12:0] mmu_page_q [0:63];
  logic        mmu_bypass_q;
  logic        mmu_rom_en_q;
  logic [5:0]  mmu_rom_base_q;
  logic [5:0]  mmu_rom_end_q;

  logic [47:0] debug_ctrl_q;
  logic [23:0] last_addr_q;
  logic [3:0]  last_sel_q;
  logic [15:0] error_count_q;

  // IRQ priority/visible view.
  logic [7:0]  irq_visible_c;
  logic [2:0]  irq_index_c;
  logic        irq_valid_c;

  always_comb begin
    irq_visible_c = irq_pending_q & irq_mask_q;
    irq_index_c   = 3'd0;
    irq_valid_c   = 1'b0;
    // Ascending order leaves the highest asserted index selected.
    for (int i = 0; i < 8; i = i + 1) begin
      if (irq_visible_c[i]) begin
        irq_index_c = i[2:0];
        irq_valid_c = 1'b1;
      end
    end
  end

  assign irq_o = irq_valid_c;
  assign irq_vector_o = irq_valid_c ? (irq_vector_base_q + {6'd0, irq_index_c})
                                    : irq_vector_base_q;

  always_comb begin
    hit_c      = 1'b0;
    sel_c      = SEL_NONE;
    csr_rdata_c = 48'd0;

    if (mmio_hit_c) begin
      case (win_c)
        4'h0: begin
          sel_c = SEL_SUP;
          case (off_c)
            SUP_CTRL: begin
              hit_c = 1'b1;
              csr_rdata_c = {46'b0, sup_profile_q, sup_priv_q};
            end
            SUP_SVC_LO: begin
              hit_c = 1'b1;
              csr_rdata_c = sup_service_lo_c;
            end
            SUP_SVC_HI: begin
              hit_c = 1'b1;
              csr_rdata_c = {16'b0, sup_service_hi_c};
            end
            SUP_FAULT_IDX: begin
              hit_c = 1'b1;
              csr_rdata_c = {46'b0, fault_index_q};
            end
            SUP_FAULT_DAT: begin
              hit_c = 1'b1;
              csr_rdata_c = fault_log_q[fault_index_q];
            end
            SUP_FAULT_STA: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, fault_ovf_q, fault_count_q,
                             fault_last_code_q};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h1: begin
          sel_c = SEL_IRQ;
          case (off_c)
            IRQ_MASK: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, irq_mask_q};
            end
            IRQ_PENDING: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, irq_pending_q};
            end
            IRQ_VEC_BASE: begin
              hit_c = 1'b1;
              csr_rdata_c = {39'b0, irq_vector_base_q};
            end
            IRQ_ACK: begin
              hit_c = 1'b1;
              csr_rdata_c = 48'd0;
            end
            IRQ_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, irq_valid_c, irq_index_c, 4'b0};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h2: begin
          sel_c = SEL_MMU;
          case (off_c)
            MMU_INDEX: begin
              hit_c = 1'b1;
              csr_rdata_c = {42'b0, mmu_index_q};
            end
            MMU_ENTRY: begin
              hit_c = 1'b1;
              csr_rdata_c = {35'b0, mmu_page_q[mmu_index_q]};
            end
            MMU_CTRL: begin
              hit_c = 1'b1;
              csr_rdata_c = {46'b0, mmu_rom_en_q, mmu_bypass_q};
            end
            MMU_ROM_BASE: begin
              hit_c = 1'b1;
              csr_rdata_c = {42'b0, mmu_rom_base_q};
            end
            MMU_ROM_END: begin
              hit_c = 1'b1;
              csr_rdata_c = {42'b0, mmu_rom_end_q};
            end
            MMU_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = 48'd0;
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h3: begin
          sel_c = SEL_TIM;
          case (off_c)
            TIM_COUNT: begin
              hit_c = 1'b1;
              csr_rdata_c = timer_count_q;
            end
            TIM_COMPARE: begin
              hit_c = 1'b1;
              csr_rdata_c = timer_compare_q;
            end
            TIM_CONTROL: begin
              hit_c = 1'b1;
              csr_rdata_c = {47'b0, timer_enable_q};
            end
            TIM_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {45'b0, timer_irq_q, timer_match_c,
                             timer_enable_q};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h4: begin
          sel_c = SEL_UART;
          case (off_c)
            UART_BAUD: begin
              hit_c = 1'b1;
              csr_rdata_c = {32'b0, uart_baud_q};
            end
            UART_TX: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, uart_tx_q};
            end
            UART_RX: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, uart_rx_q};
            end
            UART_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {44'b0, uart_frame_error_q, uart_rx_valid_q,
                             uart_tx_busy_q, !uart_tx_busy_q};
            end
            UART_CONTROL: begin
              hit_c = 1'b1;
              csr_rdata_c = 48'd0;
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h5: begin
          sel_c = SEL_DBG;
          case (off_c)
            DBG_ID: begin
              hit_c = 1'b1;
              csr_rdata_c = DEBUG_ID_VALUE;
            end
            DBG_CTRL: begin
              hit_c = 1'b1;
              csr_rdata_c = debug_ctrl_q;
            end
            DBG_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {32'b0, error_count_q};
            end
            DBG_LAST_ADDR: begin
              hit_c = 1'b1;
              csr_rdata_c = {24'b0, last_addr_q};
            end
            DBG_LAST_SEL: begin
              hit_c = 1'b1;
              csr_rdata_c = {44'b0, last_sel_q};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h8: begin
          sel_c = SEL_MATH;
          hit_c = ATTACH_MATH;  // every offset in an attached window is forwarded
        end
        4'h9: begin
          sel_c = SEL_PRINT;
          hit_c = ATTACH_PRINT;
        end
        4'hA: begin
          sel_c = SEL_MEDIA;
          hit_c = ATTACH_MEDIA;
        end
        4'hB: begin
          sel_c = SEL_UPORT;
          hit_c = 1'b1;
        end
        4'hC: begin
          sel_c = SEL_TPORT;
          hit_c = 1'b1;
        end
        default: begin
          sel_c = SEL_NONE;
          hit_c = 1'b0;
        end
      endcase
    end
  end

