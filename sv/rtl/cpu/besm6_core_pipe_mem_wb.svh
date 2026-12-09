    // ---------------------------------------------------------------------
    // MEM-WB: load-result completion, store commit and single commit point.
    // ---------------------------------------------------------------------
    assign wb_operand = ex_wb_load_q ? ex_wb_operand_q : {WORD_W{1'b0}};

    // MEM-WB floating execution.  At this point the instruction is the oldest
    // in the machine, so arch A/Y/R are exactly the values the golden core
    // passes to fpu_exec at RETIRE.  RTE consumes the incoming mode but still
    // ends with SetLogical; every other FPU op uses the decoder's rmode.
    always_comb begin
        unique case (ex_wb_rmode_q)
            RS_LOG:  wb_fpu_r_xform = (arch_r & 6'b100011) | 6'b000100;
            RS_ADD:  wb_fpu_r_xform = (arch_r & 6'b100011) | 6'b010000;
            RS_MULT: wb_fpu_r_xform = (arch_r & 6'b100011) | 6'b001000;
            default: wb_fpu_r_xform = arch_r;
        endcase
    end
    assign wb_fpu_r_in = (ex_wb_opcode_q == OP_RTE) ? arch_r : wb_fpu_r_xform;

    // Retimed FPU handshake.  The owning instruction is held in MEM-WB until
    // the unit raises result_valid_o; commit (retire) is the single ack.
    assign wb_fpu_instr = ex_wb_valid_q && ex_wb_supported_q &&
                          ex_wb_fp_active_q;
    assign fpu_abort     = clear_i || flush_all_i || dbg_abort_commit ||
                           wb_fault_hit;
    assign fpu_issue     = wb_fpu_instr && fpu_issue_ready &&
                           !ex_wb_fault_q && !wb_data_fault &&
                           !fpu_abort && !fatal_q && !halted_q && !fault_q &&
                           !fault_i && !completion_held_i;
    assign fpu_ack       = retire || dbg_abort_commit || wb_fault_hit;
    assign fpu_pending   = wb_fpu_instr && !fpu_result_valid && !fpu_abort;
    // A younger consumer may forward from MEM-WB only when that result is
    // final.  While a slow FPU operation owns MEM-WB this is low and the
    // hazard unit stalls the consumer instead of using a stale WB value.
    assign wb_fpu_ready  = !wb_fpu_instr || fpu_result_valid;

    besm6_fpu_unit u_fpu (
        .clk(clk),
        .rst(rst),
        .clear_i(fpu_abort),
        .issue_valid_i(fpu_issue),
        .issue_ready_o(fpu_issue_ready),
        .op_i(ex_wb_fp_op_q),
        .acc_i(a_o),
        .val_i(wb_operand),
        .prev_y_i(arch_y),
        .r_i(wb_fpu_r_in),
        .imm_i(ex_wb_ea_q),
        .ack_i(fpu_ack),
        .result_valid_o(fpu_result_valid),
        .busy_o(fpu_busy),
        .result_o(fpu_result)
    );

    assign wb_fpu_res = fpu_result;

    // Arithmetic intercept condition.  Div-zero and overflow are detected on
    // the retiring floating instruction, exactly like the golden core, and
    // only consume one armed E75(16) pending bit.  Overflow uses the completed
    // result only, never the held/stale value while the unit is busy.
    assign wb_intercept_div_zero = ex_wb_valid_q && ex_wb_supported_q &&
        ex_wb_fp_active_q && (ex_wb_fp_op_q == FPU_DIV) &&
        (((wb_operand ^ (wb_operand << 1)) & 48'h0000010000000000) == 48'd0);
    assign wb_intercept_overflow = ex_wb_valid_q && ex_wb_supported_q &&
        ex_wb_fp_active_q && fpu_result_valid && wb_fpu_res[96];
    assign wb_intercept_cond = intercept_pending_q &&
        (wb_intercept_div_zero || wb_intercept_overflow);

    // Extracode R publication: an ordinary E50-E77 closes with SetLogical.
    assign wb_ext_r_next = ex_wb_ext_r_we_q
        ? (((ex_wb_opcode_q >= OP_S50) && (ex_wb_opcode_q <= OP_S77))
            ? ((ex_wb_ext_r_q & 6'b100011) | 6'b000100)
            : ex_wb_ext_r_q)
        : ((arch_r & 6'b100011) | 6'b000100);

    // The WB ALU uses the latched A of the owning instruction, not the
    // architectural A (which is committed on this same edge).
    assign {unused_alu_hi_wb, wb_alu_result} =
        alu_logic_only({4'b0000, ex_wb_a_q}, {4'b0000, wb_operand},
                       ex_wb_alu_op_q);
    assign unused_alu_flags_wb = 4'd0;

    // MEM-WB stack forms recompute addresses and publication values from the
    // architectural state.  By definition MEM-WB is the oldest instruction,
    // so every older instruction has already committed and arch_c/c_active are
    // exactly this instruction's C context.
    wire [ADDR_W-1:0] wb_m15 = m_arch[15];
    wire [ADDR_W-1:0] wb_a_low = a_o[ADDR_W-1:0];
    logic [ADDR_W-1:0] wb_sel_m;
    wire [ADDR_W-1:0] wb_stack_ea;
    wire wb_sti_t15;
    wire [ADDR_W-1:0] wb_sti_load_addr;
    logic [ADDR_W-1:0] wb_stack_m15_next;
    wire [WORD_W-1:0] wb_stack_a_next;
    wire [5:0] wb_stack_r_next;
    wire wb_stack_m_b_en;
    wire [4:0] wb_stack_m_b_addr;
    wire [ADDR_W-1:0] wb_stack_m_b_next;

    always_comb begin
        if (ex_wb_reg_q == 4'd0)
            wb_sel_m = {ADDR_W{1'b0}};
        else if (ex_wb_reg_q == 4'd15)
            wb_sel_m = (ex_wb_opcode_q == OP_XTS)
                ? (wb_m15 + {{(ADDR_W-1){1'b0}}, 1'b1}) : wb_m15;
        else
            wb_sel_m = m_arch[ex_wb_reg_q];
    end

    assign wb_stack_ea = ex_wb_ea_field_q + wb_sel_m +
                         (arch_c_active ? arch_c : {ADDR_W{1'b0}});
    // Supervisor STI addresses the full 32-entry register file:
    // 0o020..0o037 are RP/RZ/MGRP/GRP/PSW/SPSW/ERET/IRET.  Truncating the
    // dynamic target to four bits turns the OS Dubna context restore
    // `STI 0o033` (IRET) into M11, so a later IJ reg=3 returns to the stale
    // monitor link instead of the interrupted task.  The ordinary form keeps
    // the historical 16-register index.  (The ITS *read* stays on the
    // four-bit path; the OS context restore uses STI and the legacy core has
    // only 16 registers.)
    wire [4:0] wb_stack_rg = (abi_sup && mmu_supervisor)
                             ? wb_stack_ea[4:0]
                             : {1'b0, wb_stack_ea[3:0]};
    assign wb_sti_t15 = (wb_stack_rg == 5'd15);
    assign wb_sti_load_addr = wb_sti_t15
        ? wb_a_low : (wb_m15 - {{(ADDR_W-1){1'b0}}, 1'b1});

    always_comb begin
        unique case (ex_wb_opcode_q)
            OP_STX:         wb_stack_m15_next = wb_m15 -
                                {{(ADDR_W-1){1'b0}}, 1'b1};
            OP_XTS, OP_ITS: wb_stack_m15_next = wb_m15 +
                                {{(ADDR_W-1){1'b0}}, 1'b1};
            OP_STI:         wb_stack_m15_next = wb_sti_t15 ? wb_a_low :
                                (wb_m15 - {{(ADDR_W-1){1'b0}}, 1'b1});
            default:        wb_stack_m15_next = wb_m15;
        endcase
    end

    // ITS is the read side of the same supervisor stack protocol used by STI:
    // SIMH case 043 does `A = mmu_load(Aex & (IS_SUPERVISOR(RUU) ? 037 :
    // 017))`.  The OS Dubna context save at 0o1207..0o1210 uses ITS 33/32/27
    // to push IRET/ERET/SPSW; truncating the target to four bits pushes
    // M13/M12/M7 instead, so the later 0o1456 STI restore returns through the
    // stale monitor link (0o1000 loop).  Use the same 5-bit supervisor index
    // as the STI write side.
    assign wb_stack_a_next = (ex_wb_opcode_q == OP_ITS)
        ? {{(WORD_W-ADDR_W){1'b0}},
           ((abi_sup && mmu_supervisor && (wb_stack_rg >= 5'd16))
              ? m_hi_arch[wb_stack_rg]
              : m_arch[wb_stack_rg[3:0]])}
        : stk_operand_q;
    assign wb_stack_r_next = (arch_r & 6'b100011) | 6'b000100;
    assign wb_stack_m_b_en   = (ex_wb_opcode_q == OP_STI) && !wb_sti_t15;
    assign wb_stack_m_b_addr = wb_stack_rg;
    assign wb_stack_m_b_next = wb_a_low;

    assign wb_stack_live = ex_wb_valid_q && ex_wb_supported_q && ex_wb_stack_q;
    assign wb_stack_busy = wb_stack_live && !stk_done_q;
    assign stack_id_hold = wb_stack_live;

    always_comb begin
        wb_stk_do_write = 1'b0;
        wb_stk_do_read  = 1'b0;
        wb_stk_last     = 1'b1;
        wb_stk_addr     = {ADDR_W{1'b0}};
        wb_stk_wdata    = {WORD_W{1'b0}};
        if (ex_wb_stack_q) begin
            unique case (ex_wb_opcode_q)
                OP_STX: begin
                    if (stk_step_q == 2'd0) begin
                        wb_stk_do_write = 1'b1;
                        wb_stk_addr     = wb_stack_ea;
                        wb_stk_wdata    = a_o;
                    end else begin
                        wb_stk_do_read  = 1'b1;
                        wb_stk_addr     = wb_m15 -
                            {{(ADDR_W-1){1'b0}}, 1'b1};
                    end
                    wb_stk_last = (stk_step_q != 2'd0);
                end
                OP_XTS: begin
                    if (stk_step_q == 2'd0) begin
                        wb_stk_do_write = 1'b1;
                        wb_stk_addr     = wb_m15;
                        wb_stk_wdata    = a_o;
                    end else begin
                        wb_stk_do_read  = 1'b1;
                        wb_stk_addr     = wb_stack_ea;
                    end
                    wb_stk_last = (stk_step_q != 2'd0);
                end
                OP_ITS: begin
                    wb_stk_do_write = 1'b1;
                    wb_stk_addr     = wb_m15;
                    wb_stk_wdata    = a_o;
                    wb_stk_last     = 1'b1;
                end
                OP_STI: begin
                    wb_stk_do_read  = 1'b1;
                    wb_stk_addr     = wb_sti_load_addr;
                    wb_stk_last     = 1'b1;
                end
                default: begin end
            endcase
        end
    end

    assign wb_stk_fire = wb_stack_busy && !stk_gap_q && wb_stack_txn_done &&
                         !dbg_abort_commit && !irq_pre_hold;

