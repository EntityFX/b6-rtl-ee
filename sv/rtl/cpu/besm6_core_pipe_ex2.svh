    // ---------------------------------------------------------------------
    // EX2: registered result-select / branch redirect / forwarding boundary.
    //
    // M3.1 adds this register between the EX1 ALU+address+condition cone and
    // the consumers that used to close the critical loop:
    //
    //   * ID forwarding muxes now read ex2_* (a register), not the EX ALU;
    //   * the taken-branch redirect is applied from ex2_branch_take_q;
    //   * MEM-WB is fed from ex2_* instead of the combinational EX stage.
    //
    // The ALU result and the operands are latched before the result-select
    // muxes, so the 48-bit ALU is not in series with the result select, the
    // branch condition/redirect or the hazard/FIFO cone.  Cost: one additional
    // pipeline stage, hence one extra RAW/load-use bubble (CPI may rise).
    // ---------------------------------------------------------------------

    // EX2 result select.  These are the only combinational consumers of the
    // EX1/EX2 register payload and they feed ID forwarding + MEM-WB.
    assign ex2_valid_o = ex2_valid_q;
    always_comb begin
        ex2_a_next = ex2_alu_result_q;
        unique case (ex2_a_source_q)
            AS_ALU:     ex2_a_next = ex2_alu_result_q;
            AS_MEMORY:  ex2_a_next = {WORD_W{1'b0}};
            AS_INDEX_M: ex2_a_next = {{(WORD_W-ADDR_W){1'b0}},
                                      ex2_selected_m_q};
            AS_Y:       ex2_a_next = ex2_y_q;
            AS_A_HOLD:  ex2_a_next = ex2_a_q;
            AS_R:       ex2_a_next = {{(WORD_W-6){1'b0}}, ex2_r_q};
            AS_M_EA:    ex2_a_next = {{(WORD_W-ADDR_W){1'b0}}, ex2_m_ea_q};
            default:    ex2_a_next = ex2_alu_result_q;
        endcase

        unique case (ex2_y_source_q)
            YS_ALU:  ex2_y_next = ex2_alu_result_q;
            YS_A:    ex2_y_next = ex2_a_q;
            YS_ZERO: ex2_y_next = {WORD_W{1'b0}};
            default: ex2_y_next = ex2_y_q;
        endcase

        if (ex2_opcode_q == OP_XTR) begin
            // A real XTR with a nonzero EA is load-like; the operand is 0 for
            // the zero-operand form, which is the only one resolved here.
            ex2_r_next = 6'd0;
        end else if (ex2_opcode_q == OP_NTR) begin
            ex2_r_next = ex2_c_applied_q[5:0];
        end else begin
            unique case (ex2_rmode_q)
                RS_LOG:  ex2_r_next = (ex2_r_q & 6'b100011) | 6'b000100;
                RS_ADD:  ex2_r_next = (ex2_r_q & 6'b100011) | 6'b010000;
                RS_MULT: ex2_r_next = (ex2_r_q & 6'b100011) | 6'b001000;
                default: ex2_r_next = ex2_r_q;
            endcase
        end

        unique case (ex2_m_source_q)
            MS_ZERO:     ex2_m_next = {ADDR_W{1'b0}};
            // VTM and the other address-field forms obey ApplyC, exactly like
            // the C# ModifiedInstructionAddress and SIMH's top-of-instruction
            // addr = ADDR(addr + M[MOD]).  The OS Dubna 0o1363 VTM 0(17)
            // copies the WTC-installed C into M17 so V1M 01376(17) selects
            // the 0o1376 context save.  The old "raw field" exception was a
            // workaround for a premature 0o75142 path that is now owned by
            // the IJ/IRET-privilege fix.
            MS_FIELD:    ex2_m_next = ex2_c_applied_q;
            MS_EFF:      ex2_m_next = ex2_ea_q;
            MS_A_LOW:    ex2_m_next = ex2_a_q[ADDR_W-1:0];
            MS_INDEX_M:  ex2_m_next = ex2_selected_m_q;
            MS_M_REG:    ex2_m_next = ex2_m_reg_q;
            MS_M_TARGET: ex2_m_next = ex2_m_target_q;
            MS_M_PLUS_M: ex2_m_next = ex2_m_sum_mm_q;
            MS_PC:       ex2_m_next = ex2_m_sum_pc_q;
            MS_M_PLUS_1: ex2_m_next = ex2_m_sum_m1_q;
            default:     ex2_m_next = {ADDR_W{1'b0}};
        endcase

        // Stack pre-decrement publishes M15-1, which is exactly its effective
        // address (the encoded field is zero and ApplyC is zero).
        if (ex2_predec_q)
            ex2_m_next = ex2_ea_q;
        // An extracode publishes M14 = EA regardless of its m_source.
        if (ex2_extracode_q)
            ex2_m_next = ex2_ea_q;
    end

    // The extracode owns the fetch stream for one extra cycle while it sits in
    // EX2, so no fetched half can pass the commit-time ext_skip_half/flush.
    assign ex2_ext_redirect = ex2_valid_q && ex2_extracode_q;
    assign ex2_ext_hold     = ex2_valid_q && ex2_extracode_q;
    // ---------------------------------------------------------------------
    // EX1/EX2 register update.
    // ---------------------------------------------------------------------
    wire ex2_global_flush = flush_all_i || hazard_flush_ex_wb_o;
    // A redirect originating at MEM-WB or an external IF control kills the
    // younger instruction in EX2 even when MEM-WB is holding (e.g. a debug
    // store watch disables the store port, which makes wb_store_wait true).
    // It must therefore take priority over wb_hold.
    wire ex2_younger_kill = selfmod_redirect || ext_redirect_kill;
    // A branch resolved in EX2 is the EX2 instruction itself: it must drain
    // to MEM-WB, so it only clears EX2 when WB is actually accepting.
    wire ex2_clear_now = ex2_younger_kill ||
                         (ex2_branch_redirect && !(wb_hold || stack_id_hold));
    // EX1 is still busy (data read / extracode service): a bubble enters EX2,
    // while the older instruction already in EX2 is allowed to drain to WB.
    wire ex2_local_hold = ex_mem_hold || ex_ext_hold;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ex2_valid_q            <= 1'b0;
            ex2_w_q                <= 24'd0;
            ex2_k_q                <= {ADDR_W{1'b0}};
            ex2_h_q                <= 1'b0;
            ex2_fault_q            <= 1'b0;
            ex2_supported_q        <= 1'b0;
            ex2_opcode_q           <= {OPCODE_W{1'b0}};
            ex2_ea_field_q         <= {ADDR_W{1'b0}};
            ex2_ea_q               <= {ADDR_W{1'b0}};
            ex2_reg_q              <= 4'd0;
            ex2_rmode_q            <= RS_HOLD;
            ex2_fp_active_q        <= 1'b0;
            ex2_fp_op_q            <= FPU_NONE;
            ex2_extracode_q        <= 1'b0;
            ex2_mmu002_q           <= 2'd0;
            ex2_mmu_fault_q        <= 1'b0;
            ex2_mmu_kind_q         <= 2'd0;
            ex2_mmu_page_q         <= 5'd0;
            ex2_ext_a_q            <= {WORD_W{1'b0}};
            ex2_ext_r_we_q         <= 1'b0;
            ex2_ext_r_q            <= 6'd0;
            ex2_ext_halt_q         <= 1'b0;
            ex2_ext_trap_q         <= 1'b0;
            ex2_ext_unsup_q        <= 1'b0;
            ex2_ext_vector_q       <= 1'b0;
            ex2_ext_vector_addr_q  <= 9'd0;
            ex2_ext_skip_q         <= 1'b0;
            ex2_write_a_q          <= 1'b0;
            ex2_write_y_q          <= 1'b0;
            ex2_write_r_q          <= 1'b0;
            ex2_write_c_q          <= 1'b0;
            ex2_stack_q            <= 1'b0;
            ex2_operand_read_q     <= 1'b0;
            ex2_is_load_q          <= 1'b0;
            ex2_branch_take_q      <= 1'b0;
            ex2_branch_addr_q      <= {ADDR_W{1'b0}};
            ex2_m_write_addr_q     <= 4'd0;
            ex2_m_write_en_q       <= 1'b0;
            ex2_m_write_b_addr_q   <= 4'd0;
            ex2_m_write_b_next_q   <= {ADDR_W{1'b0}};
            ex2_m_write_b_en_q     <= 1'b0;
            ex2_store_q            <= 1'b0;
            ex2_store_addr_q       <= {ADDR_W{1'b0}};
            ex2_store_data_q       <= {WORD_W{1'b0}};
            ex2_operand_q          <= {WORD_W{1'b0}};
            ex2_a_source_q         <= AS_ALU;
            ex2_y_source_q         <= YS_HOLD;
            ex2_m_source_q         <= MS_ZERO;
            ex2_alu_op_q           <= ALU_PASS_A;
            ex2_predec_q           <= 1'b0;
            ex2_a_q                <= {WORD_W{1'b0}};
            ex2_y_q                <= {WORD_W{1'b0}};
            ex2_r_q                <= 6'd0;
            ex2_selected_m_q       <= {ADDR_W{1'b0}};
            ex2_m_reg_q            <= {ADDR_W{1'b0}};
            ex2_m_target_q         <= {ADDR_W{1'b0}};
            ex2_m_ea_q             <= {ADDR_W{1'b0}};
            ex2_c_applied_q        <= {ADDR_W{1'b0}};
            ex2_alu_result_q       <= {WORD_W{1'b0}};
            ex2_m_sum_mm_q         <= {ADDR_W{1'b0}};
            ex2_m_sum_pc_q         <= {ADDR_W{1'b0}};
            ex2_m_sum_m1_q         <= {ADDR_W{1'b0}};
        end else if (clear_i) begin
            ex2_valid_q            <= 1'b0;
            ex2_fault_q            <= 1'b0;
            ex2_supported_q        <= 1'b0;
            ex2_extracode_q        <= 1'b0;
            ex2_mmu002_q           <= 2'd0;
            ex2_mmu_fault_q        <= 1'b0;
            ex2_mmu_kind_q         <= 2'd0;
            ex2_mmu_page_q         <= 5'd0;
            ex2_write_a_q          <= 1'b0;
            ex2_write_y_q          <= 1'b0;
            ex2_write_r_q          <= 1'b0;
            ex2_write_c_q          <= 1'b0;
            ex2_stack_q            <= 1'b0;
            ex2_operand_read_q     <= 1'b0;
            ex2_is_load_q          <= 1'b0;
            ex2_branch_take_q      <= 1'b0;
            ex2_m_write_en_q       <= 1'b0;
            ex2_m_write_b_en_q     <= 1'b0;
            ex2_store_q            <= 1'b0;
        end else if (ex2_global_flush) begin
            ex2_valid_q            <= 1'b0;
            ex2_is_load_q          <= 1'b0;
            ex2_branch_take_q      <= 1'b0;
            ex2_m_write_en_q       <= 1'b0;
            ex2_m_write_b_en_q     <= 1'b0;
            ex2_store_q            <= 1'b0;
            ex2_extracode_q        <= 1'b0;
            ex2_mmu002_q           <= 2'd0;
            ex2_mmu_fault_q        <= 1'b0;
        end else if (ex2_clear_now) begin
            // Branch/redirect resolved in EX2 (or a younger-kill at WB): the
            // EX2 instruction drains to MEM-WB, younger EX1 work is discarded.
            ex2_valid_q            <= 1'b0;
            ex2_is_load_q          <= 1'b0;
            ex2_branch_take_q      <= 1'b0;
            ex2_m_write_en_q       <= 1'b0;
            ex2_m_write_b_en_q     <= 1'b0;
            ex2_store_q            <= 1'b0;
            ex2_extracode_q        <= 1'b0;
            ex2_mmu002_q           <= 2'd0;
            ex2_mmu_fault_q        <= 1'b0;
        end else if (wb_hold || stack_id_hold) begin
            // WB cannot accept, so the EX2 payload must stay put.
        end else if (ex2_local_hold) begin
            // EX1 has not produced a result yet: insert a bubble.
            ex2_valid_q            <= 1'b0;
        end else begin
            ex2_valid_q            <= id_ex_valid_q;
            ex2_w_q                <= id_ex_w_q;
            ex2_k_q                <= id_ex_k_q;
            ex2_h_q                <= id_ex_h_q;
            ex2_fault_q            <= id_ex_fault_q || ex_data_fault;
            ex2_mmu002_q           <= id_ex_mmu002_q;
            ex2_mmu_fault_q        <= ex_mmu_read_fault_q ||
                                      ex_mmu_read_fault_accept;
            ex2_mmu_kind_q         <= 2'd2;
            ex2_mmu_page_q         <= ex_mmu_read_fault_accept
                                      ? id_ex_ea_q[14:10] : ex_mmu_read_page_q;
            ex2_supported_q        <= id_ex_supported_q;
            ex2_opcode_q           <= id_ex_opcode_q;
            ex2_ea_field_q         <= id_ex_ea_field_q;
            ex2_ea_q               <= id_ex_ea_q;
            ex2_reg_q              <= id_ex_reg_q;
            ex2_rmode_q            <= id_ex_rmode_q;
            ex2_fp_active_q        <= ex_is_fpu;
            ex2_fp_op_q            <= id_ex_fp_op_q;
            ex2_extracode_q        <= ex_ext_active;
            ex2_ext_a_q            <= ext_a_result;
            ex2_ext_r_we_q         <= ex_ext_active && ext_r_we;
            ex2_ext_r_q            <= ext_r_result;
            ex2_ext_halt_q         <= ex_ext_active && ext_halt;
            ex2_ext_trap_q         <= ex_ext_active && ext_trap;
            ex2_ext_unsup_q        <= ex_ext_active && ext_unsup;
            ex2_ext_vector_q       <= ex_ext_active && ext_vector_valid;
            ex2_ext_vector_addr_q  <= ext_vector_addr;
            // SIMH besm6_cpu.c `stop_as_extracode`: only the guest экстракоды
            // э50..э77 (octal 050..077) and long-address э20/э21 (octal
            // 0200/0210) consume the whole word and resume at the next word.
            // 002/032/033/046/047 and IJ (0o112/iret) are ordinary half-word
            // instructions; the right half still executes.
            ex2_ext_skip_q         <= ex_ext_active && !id_ex_h_q &&
                                      (((id_ex_opcode_q >= OP_S50) &&
                                        (id_ex_opcode_q <= OP_S77)) ||
                                       (id_ex_opcode_q == OP_S20) ||
                                       (id_ex_opcode_q == OP_S21));
            ex2_write_a_q          <= ex_ext_active ? ext_a_we : ex_write_a;
            ex2_write_y_q          <= ex_write_y;
            ex2_write_r_q          <= ex_ext_active
                                      ? (id_ex_write_r_q || ext_r_we)
                                      : ex_write_r;
            ex2_write_c_q          <= id_ex_write_c_q;
            ex2_stack_q            <= id_ex_stack_multi_q;
            ex2_operand_read_q     <= id_ex_operand_read_q;
            ex2_is_load_q          <= ex_is_load;
            ex2_branch_take_q      <= ex_branch_take;
            ex2_branch_addr_q      <= ex_branch_addr;
            ex2_m_write_addr_q     <= ex_ext_active ? 4'd14 : ex_m_write_addr;
            ex2_m_write_en_q       <= ex_ext_active ? ext_m14_we
                                                    : ex_m_write_en;
            ex2_m_write_b_addr_q   <= ex_ext_active ? 4'd0 : ex_m_write_b_addr;
            ex2_m_write_b_next_q   <= ex_ext_active
                                      ? {ADDR_W{1'b0}} : ex_m_write_b_next;
            ex2_m_write_b_en_q     <= ex_ext_active ? 1'b0 : ex_m_write_b_en;
            ex2_store_q            <= id_ex_write_memory_q;
            ex2_store_addr_q       <= id_ex_ea_q;
            ex2_store_data_q       <= id_ex_a_q;
            ex2_operand_q          <= ex_read_done_q ? ex_read_data_q
                                   : ex_read_req   ? mem_rdata
                                   : {WORD_W{1'b0}};
            ex2_a_source_q         <= id_ex_a_source_q;
            ex2_y_source_q         <= id_ex_y_source_q;
            ex2_m_source_q         <= id_ex_m_source_q;
            ex2_alu_op_q           <= id_ex_alu_op_q;
            ex2_predec_q           <= id_ex_predec_q;
            ex2_a_q                <= id_ex_a_q;
            ex2_y_q                <= id_ex_y_q;
            ex2_r_q                <= id_ex_r_q;
            ex2_selected_m_q       <= id_ex_selected_m_q;
            ex2_m_reg_q            <= id_ex_m_reg_q;
            ex2_m_target_q         <= id_ex_m_target_q;
            ex2_m_ea_q             <= id_ex_m_ea_q;
            ex2_c_applied_q        <= id_ex_c_applied_q;
            ex2_alu_result_q       <= ex_alu_result;
            ex2_m_sum_mm_q         <= ex_m_sum_mm;
            ex2_m_sum_pc_q         <= ex_m_sum_pc;
            ex2_m_sum_m1_q         <= ex_m_sum_m1;
        end
    end
