    // ---------------------------------------------------------------
    // Source-requirement signals for the hazard unit.
    // ---------------------------------------------------------------
    logic        id_use_a;
    logic        id_use_y;
    logic        id_use_r;
    logic        id_use_c;
    logic        id_m0_use;
    logic [3:0]  id_m0_idx;
    logic        id_m1_use;
    logic [3:0]  id_m1_idx;

    assign id_m0_idx = id_reg;
    assign id_m0_use = id_supported && (id_reg != 4'd0);

    // Forwarded M[reg] used by the address unit.
    logic [ADDR_W-1:0] id_m_reg_val;
    always_comb begin
        id_m_reg_val = m_arch[id_m0_idx];
        if (fwd_m0_o == FWD_EX)
            id_m_reg_val = ex_m_next;
        else if (fwd_m0_o == FWD_WB)
            id_m_reg_val = wb_m_next;
    end

    logic [ADDR_W-1:0] id_c_applied;
    assign id_c_applied = id_ea_field +
                          (id_c_active ? id_c_val : {ADDR_W{1'b0}});

    // Stack pre-decrement for C# STACK_LOAD_OPS: C-applied address field 0 and
    // register field 15.  XTS instead forms its second address with M15+1.
    logic id_predec;
    assign id_predec = d_stack_load && (id_c_applied == {ADDR_W{1'b0}}) &&
                       (id_reg == 4'd15);

    // Address unit: M[reg] is bypassed through the hazard mux.  M15 needs its
    // own forwarding because STX/XTS/ITS/STI and stack pre-decrement use it
    // even when the encoded register field is not 15.  XTS reads its memory
    // operand with M15+1; a stack pre-decrement reads with M15-1.
    logic [ADDR_W-1:0] id_m15_base;
    logic [ADDR_W-1:0] id_m15_au;
    always_comb begin
        id_m15_base = m_arch[15];
        if (ex_m_write_en && (ex_m_write_addr == 4'd15))
            id_m15_base = ex_m_next;
        else if (ex_m_write_b_en && (ex_m_write_b_addr == 4'd15))
            id_m15_base = ex_m_write_b_next;
        if (ex_wb_m_write_en_q && (ex_wb_m_write_addr_q == 4'd15) &&
            !ex_wb_stack_q)
            id_m15_base = wb_m_next;
        else if (ex_wb_m_write_b_en_q && (ex_wb_m_write_b_addr_q == 4'd15))
            id_m15_base = ex_wb_m_write_b_next_q;

        if (id_opcode == OP_XTS)
            id_m15_au = id_m15_base + {{(ADDR_W-1){1'b0}}, 1'b1};
        else if (id_predec)
            id_m15_au = id_m15_base - {{(ADDR_W-1){1'b0}}, 1'b1};
        else
            id_m15_au = id_m15_base;
    end

    logic [ADDR_W-1:0] m_addr [0:15];
    always_comb begin
        for (int i = 0; i <= 15; i++) begin
            m_addr[i] = m_arch[i];
        end
        m_addr[15] = id_m15_au;
        if ((id_reg != 4'd0) && (id_reg != 4'd15)) begin
            m_addr[id_reg] = id_m_reg_val;
        end
    end

    logic [ADDR_W-1:0] id_selected_m;
    logic [ADDR_W-1:0] id_ea;

    besm6_address_unit u_address (
        .ea_field_i(id_ea_field),
        .reg_i(id_reg),
        .m1_i(m_addr[1]),   .m2_i(m_addr[2]),   .m3_i(m_addr[3]),
        .m4_i(m_addr[4]),   .m5_i(m_addr[5]),   .m6_i(m_addr[6]),
        .m7_i(m_addr[7]),   .m8_i(m_addr[8]),   .m9_i(m_addr[9]),
        .m10_i(m_addr[10]), .m11_i(m_addr[11]), .m12_i(m_addr[12]),
        .m13_i(m_addr[13]), .m14_i(m_addr[14]), .m15_i(m_addr[15]),
        .c_i(id_c_val),
        .c_active_i(id_c_active),
        .effective_addr_o(id_ea),
        .selected_m_o(id_selected_m)
    );

    // Forwarded non-M sources.
    logic [WORD_W-1:0] id_a;
    logic [WORD_W-1:0] id_y;
    logic [5:0]        id_r;
    always_comb begin
        id_a = arch_a;
        if (fwd_a_o == FWD_EX)      id_a = ex_a_next;
        else if (fwd_a_o == FWD_WB) id_a = wb_a_next;

        id_y = arch_y;
        if (fwd_y_o == FWD_EX)      id_y = ex_y_next;
        else if (fwd_y_o == FWD_WB) id_y = wb_y_next;

        id_r = arch_r;
        if (fwd_r_o == FWD_EX)      id_r = ex_r_next;
        else if (fwd_r_o == FWD_WB) id_r = wb_r_next;
    end

    // Multi-step stack forms recompute all values at commit (MEM-WB) from the
    // architectural state, so they do not consume forwarded M/C in ID.  They
    // still hold the younger ID instruction while in EX/WB.
    logic id_stack_multi;
    assign id_stack_multi = id_supported &&
        ((id_opcode == OP_STX) || (id_opcode == OP_XTS) ||
         (id_opcode == OP_ITS) || (id_opcode == OP_STI));

    // Second dynamic M read (M[EA&15] for ITA, M[target] for J+M).  The index
    // is known only after the address unit has resolved EA, hence the two
    // separate hazard ports m0 (reg_field) and m1 (dynamic index).
    always_comb begin
        id_m1_use = 1'b0;
        id_m1_idx = 4'd0;
        if (id_supported && !id_stack_multi && (d_a_source == AS_M_EA)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_ea[3:0];
        end else if (id_supported && !id_stack_multi &&
                     (d_m_source == MS_M_TARGET)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_c_applied[3:0];
        end else if (id_supported && !id_stack_multi &&
                     (d_m_source == MS_M_PLUS_M)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_c_applied[3:0];
        end
    end

    logic [ADDR_W-1:0] id_m_target_val;
    always_comb begin
        id_m_target_val = m_arch[id_m1_idx];
        if (fwd_m1_o == FWD_EX)
            id_m_target_val = ex_m_next;
        else if (fwd_m1_o == FWD_WB)
            id_m_target_val = wb_m_next;
    end

    always_comb begin
        id_use_a = 1'b0;
        id_use_y = 1'b0;
        id_use_r = 1'b0;
        id_use_c = 1'b0;
        if (id_supported) begin
            id_use_a = (d_a_source == AS_ALU) ||
                       (d_a_source == AS_A_HOLD) ||
                       (d_y_source == YS_A) ||
                       (d_write_memory == 1'b1) ||
                       (d_m_source == MS_A_LOW);
            id_use_y = (d_a_source == AS_Y);
            id_use_r = !id_stack_multi &&
                       (((d_write_r == 1'b1) &&
                         (id_opcode != OP_XTR) && (id_opcode != OP_NTR)) ||
                        (id_opcode == OP_UZA) || (id_opcode == OP_U1A));
            id_use_c = id_c_active;
        end
    end

    // Multi-step stack forms freeze the younger ID instruction while they
    // are in EX.  Their M/A publications and memory sequence are resolved at
    // MEM-WB from architectural state, so no speculative forwarding from EX
    // is allowed to leak into a younger instruction.
    wire ex_stack_multi = id_ex_valid_q && id_ex_supported_q &&
                          id_ex_stack_multi_q;

    // FPU and extracode results are final only in MEM-WB (the FPU needs the
    // captured memory operand, the extracode needs the service response).
    // Marking them load-like makes the hazard unit stall a younger consumer
    // instead of forwarding a speculative EX value.
    assign ex_is_ext = id_ex_valid_q && id_ex_supported_q &&
                       id_ex_extracode_q;
    assign ex_is_fpu = id_ex_valid_q && id_ex_supported_q &&
                       id_ex_fp_active_q;

    // IJ in supervisor mode is a return, not an extracode transfer: it does
    // not start the service controller, publish M14, or consume an operand.
    assign ex_sup_ret_instr = ex_is_ext &&
                              (id_ex_opcode_q == OP_IJ) &&
                              (sup_mode != 2'd0);
    wire ex_ext_active = ex_is_ext && !ex_sup_ret_instr;
    // Speculative data-read fault for this instruction.  Store-side faults are
    // checked at MEM-WB where the write actually commits.
    wire ex_data_fault = ex_need_read && !wb_stack_live &&
                         !id_ex_dbg_read_kill && data_fault_i;

