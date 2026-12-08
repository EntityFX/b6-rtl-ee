    // ---------------------------------------------------------------------
    // EX1: 48-bit logic ALU, EA/address arithmetic, branch condition/target,
    // M publication arithmetic and the memory-request intent.
    //
    // M3.1 split: none of the results below are forwarded directly.  They are
    // latched into the EX1/EX2 register (besm6_core_pipe_ex2.svh); EX2 does
    // the final result select and MEM-WB does the commit.  This removes the
    // ALU and the 48-bit branch condition from the ID-forwarding, redirect and
    // fetch-FIFO control cone.
    // ---------------------------------------------------------------------
    // The pipeline decoder emits only PASS_A/AND/OR/XOR; ADD/SUB/REVSUB are
    // never produced.  A logic-only ALU removes two 52-bit adders from the
    // pipe; the golden core keeps the shared besm6_alu.
    function automatic logic [ALU_W-1:0] alu_logic_only(
        input logic [ALU_W-1:0] a,
        input logic [ALU_W-1:0] b,
        input logic [2:0]       op
    );
        case (op)
            ALU_PASS_A: alu_logic_only = a;
            ALU_PASS_B: alu_logic_only = b;
            ALU_AND:    alu_logic_only = a & b;
            ALU_OR:     alu_logic_only = a | b;
            ALU_XOR:    alu_logic_only = a ^ b;
            default:    alu_logic_only = '0;
        endcase
    endfunction

    assign {unused_alu_hi_ex, ex_alu_result} =
        alu_logic_only({4'b0000, id_ex_a_q}, {ALU_W{1'b0}}, id_ex_alu_op_q);
    assign unused_alu_flags_ex = 4'd0;

    // Address/target arithmetic that EX2 must not recompute.  These are the
    // only real adders in EX1 besides the (logic-only) ALU.
    assign ex_m_sum_mm = id_ex_m_target_q + id_ex_m_reg_q;
    assign ex_m_sum_pc = id_ex_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
    assign ex_m_sum_m1 = id_ex_selected_m_q + {{(ADDR_W-1){1'b0}}, 1'b1};

    wire ex_ea_zero = (id_ex_ea_q == {ADDR_W{1'b0}});
    // A real data read is issued only for a nonzero operand address.  A
    // multi-step stack form issues its own transactions from MEM-WB.
    assign ex_need_read = id_ex_valid_q && id_ex_supported_q &&
                          id_ex_operand_read_q && !ex_ea_zero;
    // A debug memory watch suppresses the transaction intent before it can
    // reach memory or start an extracode service.  The instruction is still
    // killed at MEM-WB, where the golden core would have aborted it; reads
    // have no architectural side effect, so suppressing the speculative read
    // is exact.  The E67 instruction that arms the watch is never the target
    // of its own arm.
    assign id_ex_dbg_read_kill = id_ex_valid_q && id_ex_supported_q &&
        !id_ex_stack_multi_q && id_ex_operand_read_q &&
        dbg_mem_armed_q && (dbg_mem_mode_q == 2'd2) &&
        (dbg_mem_addr_q == id_ex_ea_q) &&
        !(id_ex_extracode_q && (id_ex_opcode_q == OP_S67));
    // Stack, FPU and extracode values are final only at commit.
    assign ex_is_load = ex_need_read || ex_stack_multi || ex_is_fpu ||
                        ex_ext_active;
    // An extracode owns the whole word and the service may rewrite memory, so
    // the fetch stream is redirected/flushed for the entire EX hold.  The
    // extracode itself stays in EX1; only younger fetch/ID work is discarded.
    // The EX2 stage repeats the redirect/freeze for one more cycle so no
    // fetched half can slip past before the commit-time skip is applied.
    assign ex_ext_redirect = ex_ext_active;
    assign ex_read_req = ex_need_read && !wb_stack_live && !id_ex_dbg_read_kill;
    assign ex_is_c_writer = id_ex_valid_q && id_ex_supported_q &&
                            id_ex_write_c_q;

    wire ex_atx_stack = (id_ex_opcode_q == OP_ATX) &&
                        (id_ex_c_applied_q == {ADDR_W{1'b0}}) &&
                        (id_ex_reg_q == 4'd15);

    always_comb begin
        if (id_ex_m_target_from_eff_q)
            ex_m_write_addr = id_ex_ea_q[3:0];
        else if (id_ex_m_target_from_field_q)
            ex_m_write_addr = id_ex_c_applied_q[3:0];
        else
            ex_m_write_addr = id_ex_reg_q;

        // A branch condition uses the forwarded A/R and M[reg] that ID
        // already captured into ID/EX.  It is latched into EX2; the redirect
        // is therefore driven by a register, not by this cone.
        ex_branch_take = 1'b0;
        if (id_ex_valid_q && id_ex_branch_q && id_ex_supported_q) begin
            unique case (id_ex_opcode_q)
                OP_UJ, OP_VJM: ex_branch_take = 1'b1;
                OP_VZM, OP_S36: ex_branch_take =
                    (id_ex_selected_m_q == {ADDR_W{1'b0}});
                OP_V1M, OP_VLM: ex_branch_take =
                    (id_ex_selected_m_q != {ADDR_W{1'b0}});
                OP_UZA: begin
                    if (id_ex_r_q[4])      ex_branch_take = ~id_ex_a_q[40];
                    else if (id_ex_r_q[3]) ex_branch_take = id_ex_a_q[47];
                    else if (id_ex_r_q[2]) ex_branch_take =
                        (id_ex_a_q == {WORD_W{1'b0}});
                    else                   ex_branch_take = 1'b0;
                end
                OP_U1A: begin
                    if (id_ex_r_q[4])      ex_branch_take = id_ex_a_q[40];
                    else if (id_ex_r_q[3]) ex_branch_take = ~id_ex_a_q[47];
                    else if (id_ex_r_q[2]) ex_branch_take =
                        (id_ex_a_q != {WORD_W{1'b0}});
                    else                   ex_branch_take = 1'b0;
                end
                default: ex_branch_take = 1'b0;
            endcase
        end

        unique case (id_ex_branch_source_q)
            BS_EFFECTIVE: ex_branch_addr = id_ex_ea_q;
            BS_FIELD:     ex_branch_addr = id_ex_c_applied_q;
            default:      ex_branch_addr = id_ex_ea_q;
        endcase

        // Stack forms always publish M15 through the primary port.  STI adds
        // a second M[EA&15] write unless the target is M15 itself.
        if (id_ex_stack_multi_q || id_ex_predec_q)
            ex_m_write_addr = 4'd15;

        ex_m_write_b_en   = id_ex_valid_q && id_ex_supported_q &&
                            (id_ex_opcode_q == OP_STI) &&
                            (id_ex_ea_q[3:0] != 4'd15);
        ex_m_write_b_addr = id_ex_ea_q[3:0];
        ex_m_write_b_next = id_ex_a_q[ADDR_W-1:0];

        // An extracode may publish A and R through the external service, so
        // the hazard unit must treat both as pending while it is in EX1.  The
        // real write enables are resolved at commit from the service response.
        ex_write_a = (id_ex_write_a_q && id_ex_valid_q) || ex_ext_active;
        ex_write_y = id_ex_write_y_q && id_ex_valid_q;
        ex_write_r = (id_ex_write_r_q && id_ex_valid_q) || ex_ext_active;

        // Every accepted extracode publishes M14 = EA.  This is the only M
        // write an extracode makes; the value also feeds WB forwarding so a
        // younger instruction reading M14 waits for the commit.
        if (ex_ext_active) begin
            ex_m_write_addr = 4'd14;
        end

        // ATX increments M15 only for the architectural stack form; VLM
        // publishes only when its branch condition is true.  This assignment
        // is deliberately after ex_branch_take so it observes the value
        // computed in this evaluation, not the previous one.  Pre-decrement
        // and the multi-step stack forms always publish M15.
        ex_m_write_en = id_ex_valid_q && id_ex_supported_q &&
                        ((id_ex_write_m_q &&
                          ((id_ex_opcode_q != OP_ATX) || ex_atx_stack) &&
                          ((id_ex_opcode_q != OP_VLM) || ex_branch_take)) ||
                         id_ex_predec_q ||
                         id_ex_stack_multi_q ||
                         ex_ext_active);
    end
