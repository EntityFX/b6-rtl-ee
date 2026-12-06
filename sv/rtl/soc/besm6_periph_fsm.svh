  // -------------------------------------------------------------------------
  // Main bus FSM, supervisor/IRQ/MMU/debug CSRs and fault logging.
  // -------------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      ready_o        <= 1'b0;
      rdata_o        <= 48'd0;
      error_o        <= 1'b0;
      busy_q         <= 1'b0;
      req_done_q     <= 1'b0;
      periph_sel_q   <= SEL_NONE;
      q_write_q      <= 1'b0;
      q_addr_q       <= 24'd0;
      q_wdata_q      <= 48'd0;
      q_be_q         <= 6'd0;
      q_size_q       <= 2'd0;
      q_rd_mask_q    <= 48'd0;

      sup_priv_q     <= 1'b0;
      sup_profile_q  <= 1'b0;
      sup_service_q  <= 80'd0;

      fault_index_q  <= 2'd0;
      fault_count_q  <= 3'd0;
      fault_ovf_q    <= 1'b0;
      fault_last_code_q <= 4'd0;
      fault_seq_q    <= 8'd0;
      fault_wr_q     <= 2'd0;
      for (int i = 0; i < 4; i = i + 1)
        fault_log_q[i] <= 48'd0;

      irq_mask_q        <= 8'd0;
      irq_vector_base_q <= 9'd0;

      mmu_index_q    <= 6'd0;
      mmu_bypass_q   <= 1'b0;
      mmu_rom_en_q   <= 1'b0;
      mmu_rom_base_q <= 6'd0;
      mmu_rom_end_q  <= 6'd0;
      for (int i = 0; i < 64; i = i + 1)
        mmu_page_q[i] <= 13'd0;

      debug_ctrl_q <= 48'd0;
      last_addr_q  <= 24'd0;
      last_sel_q   <= SEL_NONE;
      error_count_q <= 16'd0;
    end else begin
      // Completion pulses are one cycle wide.
      ready_o <= 1'b0;
      error_o <= 1'b0;

      if (!req_i)
        req_done_q <= 1'b0;

      // Observation of the most recent accepted address/select.
      if (req_i && !busy_q && !req_done_q) begin
        last_addr_q <= addr_i;
        last_sel_q  <= sel_c;
      end

      if (busy_q) begin
        if (periph_done_c) begin
          ready_o    <= 1'b1;
          error_o    <= 1'b0;
          rdata_o    <= q_write_q ? 48'd0 : (periph_rdata_c & q_rd_mask_q);
          busy_q     <= 1'b0;
          req_done_q <= 1'b1;
        end
      end else if (req_i && !req_done_q) begin
        if (!hit_c || !width_ok_c || csr_field_err_c) begin
          // Explicit unmapped / bad-width / out-of-field-lane error.
          ready_o     <= 1'b1;
          error_o     <= 1'b1;
          rdata_o     <= 48'd0;
          req_done_q  <= 1'b1;
          error_count_q <= error_count_q + 16'd1;
          fault_log_q[fault_wr_q] <= fault_entry(
              !hit_c ? 4'd1 : 4'd2, addr_i, fault_seq_q);
          fault_last_code_q <= !hit_c ? 4'd1 : 4'd2;
          fault_seq_q  <= fault_seq_q + 8'd1;
          fault_wr_q   <= fault_wr_q + 2'd1;
          if (fault_count_q != 3'd4)
            fault_count_q <= fault_count_q + 3'd1;
          else
            fault_ovf_q <= 1'b1;
        end else if (is_periph_c) begin
          // Hold one peripheral request until its done_i.
          busy_q       <= 1'b1;
          periph_sel_q <= sel_c;
          q_write_q    <= write_i;
          q_addr_q     <= addr_i;
          q_wdata_q    <= wdata_i;
          q_be_q       <= be_i;
          q_size_q     <= size_i;
          q_rd_mask_q  <= wr_mask_c;
        end else begin
          // CSR access completes in this cycle.
          ready_o    <= 1'b1;
          error_o    <= 1'b0;
          rdata_o    <= write_i ? 48'd0 : (csr_rdata_c & wr_mask_c);
          req_done_q <= 1'b1;
        end
      end

      // CSR writes (the read mux above returns the pre-write value).
      if (csr_we_c) begin
        case (sel_c)
          SEL_SUP: begin
            case (off_c)
              SUP_CTRL: begin
                if (be_i[0]) begin
                  sup_priv_q    <= wdata_i[0];
                  sup_profile_q <= wdata_i[1];
                end
              end
              SUP_SVC_LO: begin
                sup_service_q[47:0] <= merge48(sup_service_q[47:0],
                                               wdata_i, be_i);
              end
              SUP_SVC_HI: begin
                // 32-bit field [79:48]: field-specific merge of lanes 0..3.
                sup_service_q[79:48] <= {
                  be_i[3] ? wdata_i[31:24] : sup_service_q[79:72],
                  be_i[2] ? wdata_i[23:16] : sup_service_q[71:64],
                  be_i[1] ? wdata_i[15:8]  : sup_service_q[63:56],
                  be_i[0] ? wdata_i[7:0]   : sup_service_q[55:48]
                };
              end
              SUP_FAULT_IDX: begin
                if (be_i[0])
                  fault_index_q <= wdata_i[1:0];
              end
              SUP_FAULT_DAT: begin
                fault_log_q[fault_index_q] <=
                    merge48(fault_log_q[fault_index_q], wdata_i, be_i);
                if (fault_count_q < ({1'b0, fault_index_q} + 3'd1))
                  fault_count_q <= {1'b0, fault_index_q} + 3'd1;
                if (be_i[5])
                  fault_last_code_q <= wdata_i[43:40];
              end
              default: ; // read-only/status
            endcase
          end

          SEL_IRQ: begin
            case (off_c)
              IRQ_MASK: begin
                if (be_i[0])
                  irq_mask_q <= wdata_i[7:0];
              end
              IRQ_VEC_BASE: begin
                if (be_i[0])
                  irq_vector_base_q <= wdata_i[8:0];
              end
              default: ; // pending/ack handled in the IRQ block
            endcase
          end

          SEL_MMU: begin
            case (off_c)
              MMU_INDEX: begin
                if (be_i[0])
                  mmu_index_q <= wdata_i[5:0];
              end
              MMU_ENTRY: begin
                if (be_i[0] || be_i[1])
                  // 13-bit field: only wdata[12:0] is merged.  Lane 1 is
                  // partial; non-zero wdata[15:13] was already rejected above.
                  mmu_page_q[mmu_index_q] <= {
                    be_i[1] ? wdata_i[12:8] : mmu_page_q[mmu_index_q][12:8],
                    be_i[0] ? wdata_i[7:0]  : mmu_page_q[mmu_index_q][7:0]
                  };
              end
              MMU_CTRL: begin
                if (be_i[0]) begin
                  mmu_bypass_q <= wdata_i[0];
                  mmu_rom_en_q <= wdata_i[1];
                end
              end
              MMU_ROM_BASE: begin
                if (be_i[0])
                  mmu_rom_base_q <= wdata_i[5:0];
              end
              MMU_ROM_END: begin
                if (be_i[0])
                  mmu_rom_end_q <= wdata_i[5:0];
              end
              default: ; // status/reserved
            endcase
          end

          SEL_DBG: begin
            if (off_c == DBG_CTRL)
              debug_ctrl_q <= merge48(debug_ctrl_q, wdata_i, be_i);
          end

          default: ; // timer/UART writes live in their own blocks
        endcase
      end
    end
  end

