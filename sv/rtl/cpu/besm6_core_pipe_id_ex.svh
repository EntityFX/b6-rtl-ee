    // ---------------------------------------------------------------------
    // ID/EX register.
    // ---------------------------------------------------------------------
    assign id_ex_valid_o       = id_ex_valid_q;
    assign id_ex_w_o           = id_ex_w_q;
    assign id_ex_k_o           = id_ex_k_q;
    assign id_ex_h_o           = id_ex_h_q;
    assign id_ex_fetch_fault_o = id_ex_fault_q;

    // A branch resolved in EX does not clear ID/EX (the branch itself lives
    // there).  An external redirect has no owning instruction in EX, so it
    // does clear it.  Internal branches only clear IF/ID.
    wire ext_redirect_kill = redirect_i || ext_skip_half_i ||
                             wb_ext_vector_redirect || wb_dbg_arm_redirect ||
                             dbg_abort_commit || irq_take ||
                             wb_sup_ret || wb_intercept_take ||
                             mmu_trap_entry || mmu002_redirect || psw_redirect;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            id_ex_valid_q        <= 1'b0;
            id_ex_w_q            <= 24'd0;
            id_ex_k_q            <= {ADDR_W{1'b0}};
            id_ex_h_q            <= 1'b0;
            id_ex_fault_q        <= 1'b0;
            id_ex_supported_q    <= 1'b0;
            id_ex_opcode_q       <= {OPCODE_W{1'b0}};
            id_ex_ea_field_q     <= {ADDR_W{1'b0}};
            id_ex_reg_q          <= 4'd0;
            id_ex_fp_active_q    <= 1'b0;
            id_ex_fp_op_q        <= FPU_NONE;
            id_ex_extracode_q    <= 1'b0;
            id_ex_mmu002_q       <= 2'd0;
            id_ex_operand_read_q <= 1'b0;
            id_ex_write_memory_q <= 1'b0;
            id_ex_write_a_q      <= 1'b0;
            id_ex_write_y_q      <= 1'b0;
            id_ex_write_r_q      <= 1'b0;
            id_ex_write_m_q      <= 1'b0;
            id_ex_write_c_q      <= 1'b0;
            id_ex_predec_q       <= 1'b0;
            id_ex_stack_multi_q  <= 1'b0;
            id_ex_m_target_from_eff_q   <= 1'b0;
            id_ex_m_idx_q        <= 5'd0;
            id_ex_m_target_from_field_q <= 1'b0;
            id_ex_branch_q       <= 1'b0;
            id_ex_branch_source_q<= BS_EFFECTIVE;
            id_ex_alu_op_q       <= ALU_PASS_A;
            id_ex_rmode_q        <= RS_HOLD;
            id_ex_a_source_q     <= AS_ALU;
            id_ex_m_source_q     <= MS_ZERO;
            id_ex_y_source_q     <= YS_HOLD;
            id_ex_ea_q           <= {ADDR_W{1'b0}};
            id_ex_c_applied_q    <= {ADDR_W{1'b0}};
            id_ex_selected_m_q   <= {ADDR_W{1'b0}};
            id_ex_m_reg_q        <= {ADDR_W{1'b0}};
            id_ex_m_target_q     <= {ADDR_W{1'b0}};
            id_ex_m_ea_q         <= {ADDR_W{1'b0}};
            id_ex_a_q            <= {WORD_W{1'b0}};
            id_ex_y_q            <= {WORD_W{1'b0}};
            id_ex_r_q            <= 6'd0;
            ex_read_done_q       <= 1'b0;
            ex_read_data_q       <= {WORD_W{1'b0}};
            ex_mmu_read_fault_q  <= 1'b0;
            ex_mmu_read_page_q   <= 5'd0;
        end else if (clear_i) begin
            id_ex_valid_q        <= 1'b0;
            id_ex_w_q            <= 24'd0;
            id_ex_k_q            <= {ADDR_W{1'b0}};
            id_ex_h_q            <= 1'b0;
            id_ex_fault_q        <= 1'b0;
            id_ex_supported_q    <= 1'b0;
            id_ex_opcode_q       <= {OPCODE_W{1'b0}};
            id_ex_ea_field_q     <= {ADDR_W{1'b0}};
            id_ex_reg_q          <= 4'd0;
            id_ex_fp_active_q    <= 1'b0;
            id_ex_fp_op_q        <= FPU_NONE;
            id_ex_extracode_q    <= 1'b0;
            id_ex_mmu002_q       <= 2'd0;
            id_ex_operand_read_q <= 1'b0;
            id_ex_write_memory_q <= 1'b0;
            id_ex_write_a_q      <= 1'b0;
            id_ex_write_y_q      <= 1'b0;
            id_ex_write_r_q      <= 1'b0;
            id_ex_write_m_q      <= 1'b0;
            id_ex_write_c_q      <= 1'b0;
            id_ex_predec_q       <= 1'b0;
            id_ex_stack_multi_q  <= 1'b0;
            id_ex_m_target_from_eff_q   <= 1'b0;
            id_ex_m_idx_q        <= 5'd0;
            id_ex_m_target_from_field_q <= 1'b0;
            id_ex_branch_q       <= 1'b0;
            id_ex_branch_source_q<= BS_EFFECTIVE;
            id_ex_alu_op_q       <= ALU_PASS_A;
            id_ex_rmode_q        <= RS_HOLD;
            id_ex_a_source_q     <= AS_ALU;
            id_ex_m_source_q     <= MS_ZERO;
            id_ex_y_source_q     <= YS_HOLD;
            id_ex_ea_q           <= {ADDR_W{1'b0}};
            id_ex_c_applied_q    <= {ADDR_W{1'b0}};
            id_ex_selected_m_q   <= {ADDR_W{1'b0}};
            id_ex_m_reg_q        <= {ADDR_W{1'b0}};
            id_ex_m_target_q     <= {ADDR_W{1'b0}};
            id_ex_m_ea_q         <= {ADDR_W{1'b0}};
            id_ex_a_q            <= {WORD_W{1'b0}};
            id_ex_y_q            <= {WORD_W{1'b0}};
            id_ex_r_q            <= 6'd0;
            ex_read_done_q       <= 1'b0;
            ex_read_data_q       <= {WORD_W{1'b0}};
            ex_mmu_read_fault_q  <= 1'b0;
        end else if (flush_all_i || hazard_flush_id_ex_o ||
                     selfmod_flush_id_ex || selfmod_redirect ||
                     ex2_branch_redirect) begin
            // M3.1: a branch resolved in EX2 or a store-coherence redirect
            // whose oldest younger instruction is in EX2 must kill the
            // younger instruction in EX1 even if EX1 is otherwise holding
            // for a data read or an extracode service.
            id_ex_valid_q <= 1'b0;
            ex_read_done_q <= 1'b0;
        end else if (ext_redirect_kill) begin
            id_ex_valid_q <= 1'b0;
            ex_read_done_q <= 1'b0;
        end else if (ex_hold) begin
            // Hold the EX instruction while its data port completes.  A
            // protection fault is a completed 'read' with zero data: it is
            // latched here and becomes a precise MEM-WB exception.
            if (ex_read_accept) begin
                ex_read_done_q <= 1'b1;
                ex_read_data_q <= mem_rdata;
                ex_mmu_read_fault_q <= ex_mmu_read_fault_accept;
                ex_mmu_read_page_q  <= id_ex_ea_q[14:10];
            end
        end else if (stall_if_total || hazard_flush_if_id_o) begin
            // Load-use bubble, or the younger ID instruction was killed by a
            // branch resolved in EX.  The branch itself is the current ID/EX
            // value and is still captured by EX/MEM-WB on this same edge.
            id_ex_valid_q <= 1'b0;
            ex_read_done_q <= 1'b0;
            ex_mmu_read_fault_q <= 1'b0;
            ex_mmu_read_page_q  <= 5'd0;
        end else begin
            id_ex_valid_q        <= if_id_valid_q;
            id_ex_w_q            <= if_id_w_q;
            id_ex_k_q            <= if_id_k_q;
            id_ex_h_q            <= if_id_h_q;
            id_ex_fault_q        <= if_id_fault_q;
            id_ex_supported_q    <= id_supported;
            id_ex_opcode_q       <= id_opcode;
            id_ex_ea_field_q     <= id_ea_field;
            id_ex_reg_q          <= id_reg;
            id_ex_fp_active_q    <= d_fp_active;
            id_ex_fp_op_q        <= d_fp_op;
            id_ex_extracode_q    <= d_extracode;
            id_ex_mmu002_q       <= id_mmu002;
            id_ex_operand_read_q <= d_operand_read && !id_sup_ret_instr &&
                                    !id_is_mmu002;
            id_ex_write_memory_q <= d_write_memory;
            id_ex_write_a_q      <= d_write_a;
            id_ex_write_y_q      <= d_write_y;
            id_ex_write_r_q      <= d_write_r;
            id_ex_write_m_q      <= d_write_m;
            id_ex_write_c_q      <= d_write_c;
            id_ex_predec_q       <= id_predec;
            id_ex_stack_multi_q  <= id_stack_multi;
            id_ex_m_target_from_eff_q   <= d_m_target_from_eff;
            id_ex_m_idx_q        <= id_m_idx;
            id_ex_m_target_from_field_q <= d_m_target_from_field;
            id_ex_branch_q       <= d_branch;
            id_ex_branch_source_q<= d_branch_source;
            id_ex_alu_op_q       <= d_alu_op;
            id_ex_rmode_q        <= d_rmode;
            id_ex_a_source_q     <= d_a_source;
            id_ex_m_source_q     <= d_m_source;
            id_ex_y_source_q     <= d_y_source;
            id_ex_ea_q           <= id_ea;
            id_ex_c_applied_q    <= id_c_applied;
            id_ex_selected_m_q   <= id_selected_m;
            id_ex_m_reg_q        <= id_m_reg_val;
            id_ex_m_target_q     <= id_m_target_val;
            id_ex_m_ea_q         <= id_m_target_val;
            id_ex_a_q            <= id_a;
            id_ex_y_q            <= id_y;
            id_ex_r_q            <= id_r;
            ex_read_done_q       <= 1'b0;
            ex_read_data_q       <= {WORD_W{1'b0}};
            ex_mmu_read_fault_q  <= 1'b0;
            ex_mmu_read_page_q   <= 5'd0;
        end
    end

