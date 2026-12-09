    // ---------------------------------------------------------------------
    // Native IRQ entry (C# EnterExternal).
    //
    // The golden core advances K/H at PVR, so at RETIRE its k_o/h_o already
    // describe the *next* half-word and arch_regs saves M27 = k_o and
    // M23[8] = h_o.  The pipeline advances K/H at RETIRE, so an IRQ-retiring
    // instruction first gets one MEM-WB pre-advance cycle; the save then sees
    // the same next-sequential image and the ordinary advance is suppressed.
    // ---------------------------------------------------------------------
    assign irq_next_k = ex_wb_k_q + {{(ADDR_W-1){1'b0}}, ex_wb_h_q};
    assign irq_next_h = ~ex_wb_h_q;
    assign wb_sup_ret_candidate = ex_wb_valid_q && ex_wb_supported_q &&
                                  (ex_wb_opcode_q == OP_IJ) &&
                                  (sup_mode != 2'd0) && !ex_wb_extracode_q;
    // Same block set as the golden core.  A blocked cause keeps irq_pending_q
    // set and is retried at the next RETIRE.  PSW БлПр (M21 bit 10, 0o2000)
    // masks external interrupts exactly like SIMH's `! (M[PSW] &
    // PSW_INTR_DISABLE) && (GRP & MGRP)` condition.
    assign irq_block = (abi_sup && psw_arch[10]) ||
                       dbg_abort_commit || dbg_pending_q || fatal_q ||
                       halted_q || fault_q || fault_i ||
                       wb_unsupported_hit || wb_fault_hit ||
                       wb_sup_ret_candidate ||
                       (ex_wb_opcode_q == OP_STOP) ||
                       (ex_wb_extracode_q &&
                        (ex_wb_ext_vector_q || ex_wb_ext_halt_q ||
                         ex_wb_ext_trap_q || ex_wb_ext_unsup_q));
    assign irq_wants = irq_pending_q && ex_wb_valid_q && ex_wb_supported_q &&
                       !irq_block && !clear_i && !flush_all_i &&
                       !vec_entry_wait_q && !vec_entry_pre_q &&
                       !fpu_pending &&
                       (!ex_wb_store_q || wb_store_done) &&
                       (!ex_wb_stack_q || stk_done_q);
    assign irq_pre_hold = irq_wants && !irq_pre_q;

    assign wb_m_next = wb_stack_live ? wb_stack_m15_next : ex_wb_m_next_q;

    // C installers: UTC stores its effective address, WTC the low 15 bits of
    // its memory operand.  Both leave C untouched when the new value is zero,
    // exactly like the golden c_write_en gate.
    always_comb begin
        wb_c_value = (ex_wb_opcode_q == OP_WTC)
            ? wb_operand[ADDR_W-1:0] : ex_wb_ea_q;
    end
    assign wb_c_write_actual = ex_wb_valid_q && ex_wb_supported_q &&
                               ex_wb_write_c_q &&
                               (wb_c_value != {ADDR_W{1'b0}}) && !fatal_q;

    always_comb begin
        wb_a_next = ex_wb_a_next_q;
        wb_y_next = ex_wb_y_next_q;
        wb_r_next = ex_wb_r_next_q;
        if (ex_wb_load_q) begin
            unique case (ex_wb_a_source_q)
                AS_ALU:     wb_a_next = wb_alu_result[WORD_W-1:0];
                AS_MEMORY:  wb_a_next = wb_operand;
                default:    wb_a_next = ex_wb_a_next_q;
            endcase
            unique case (ex_wb_y_source_q)
                YS_ALU:  wb_y_next = wb_alu_result[WORD_W-1:0];
                default: wb_y_next = ex_wb_y_next_q;
            endcase
            if (ex_wb_opcode_q == OP_XTR)
                wb_r_next = wb_operand[46:41];
        end
        if (ex_wb_stack_q) begin
            wb_a_next = wb_stack_a_next;
            wb_y_next = arch_y;
            wb_r_next = wb_stack_r_next;
        end
        if (ex_wb_fp_active_q) begin
            wb_a_next = wb_fpu_res[47:0];
            wb_y_next = wb_fpu_res[95:48];
            wb_r_next = wb_fpu_r_xform;
        end
        if (ex_wb_extracode_q) begin
            wb_a_next = ex_wb_ext_a_q;
            wb_y_next = arch_y;
            wb_r_next = wb_ext_r_next;
        end
    end

