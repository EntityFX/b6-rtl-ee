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
    // M3.1: the youngest forwardable producer is the EX1/EX2 register (EX2),
    // not the EX1 ALU/condition cone.  An instruction still in EX1 is detected
    // by the hazard unit and stalls ID for one cycle instead.
    always_comb begin
        id_m_reg_val = m_arch[id_m0_idx];
        if (fwd_m0_o == FWD_EX)
            id_m_reg_val = ex2_m_next;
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
        if (ex2_m_write_en_q && (ex2_m_write_addr_q == 4'd15))
            id_m15_base = ex2_m_next;
        else if (ex2_m_write_b_en_q && (ex2_m_write_b_addr_q == 4'd15))
            id_m15_base = ex2_m_write_b_next_q;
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

    // besm6_address_unit would present M[reg] with M15 replaced by its
    // increment/decrement image and then select that same index.  Building
    // the 16-entry m_addr image and a 16:1 mux for a value that is already
    // available as id_m_reg_val/id_m15_au only adds a crossbar to the ID
    // stage; the direct select below is the same equation:
    //   reg = 0  -> 0 (M0)
    //   reg = 15 -> M15 +/- 1 (id_m15_au)
    //   else     -> forwarded M[reg] (id_m_reg_val)
    logic [ADDR_W-1:0] id_selected_m;
    logic [ADDR_W-1:0] id_ea;

    always_comb begin
        id_selected_m = id_m_reg_val;
        if (id_reg == 4'd0)
            id_selected_m = {ADDR_W{1'b0}};
        else if (id_reg == 4'd15)
            id_selected_m = id_m15_au;
        id_ea = id_ea_field + id_selected_m +
                (id_c_active ? id_c_val : {ADDR_W{1'b0}});
    end

    // Forwarded non-M sources.
    logic [WORD_W-1:0] id_a;
    logic [WORD_W-1:0] id_y;
    logic [5:0]        id_r;
    always_comb begin
        id_a = arch_a;
        // 002 0237 publishes GRP through the MMU002 commit path, not through
        // the ordinary WB ALU result.  Forward the live GRP image when the
        // younger instruction consumes A in the same word (the DD 0o351 poll
        // is `002 0237` followed immediately by `AAX`).
        if (fwd_a_o == FWD_EX)
            id_a = (ex2_mmu002_q == 2'd2) ? (grp_q | grp_wired_i)
                                          : ex2_a_next;
        else if (fwd_a_o == FWD_WB)
            id_a = (ex_wb_mmu002_q == 2'd2) ? (grp_q | grp_wired_i)
                                            : wb_a_next;

        id_y = arch_y;
        if (fwd_y_o == FWD_EX)      id_y = ex2_y_next;
        else if (fwd_y_o == FWD_WB) id_y = wb_y_next;

        id_r = arch_r;
        if (fwd_r_o == FWD_EX)      id_r = ex2_r_next;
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
    //
    // ABI: with the kernel ABI enabled the supervisor register file is 32
    // entries, selected by the low five bits of EA (017 PSW, 027 SPSW,
    // 032 ERET, 033 IRET).  The ordinary 16-register path is unchanged.
    wire [4:0] id_ea_idx    = abi_sup ? id_ea[4:0]
                                      : {1'b0, id_ea[3:0]};
    wire [4:0] id_field_idx = abi_sup ? id_c_applied[4:0]
                                      : {1'b0, id_c_applied[3:0]};
    assign id_m_idx = ((id_opcode == OP_MTJ) ||
                       (id_opcode == OP_J_PLUS_M)) ? id_field_idx : id_ea_idx;

    logic [4:0] id_sup_idx;
    always_comb begin
        id_sup_idx = id_ea_idx;
        if ((d_m_source == MS_M_TARGET) || (d_m_source == MS_M_PLUS_M))
            id_sup_idx = id_field_idx;
    end

    always_comb begin
        id_m1_use = 1'b0;
        id_m1_idx = 4'd0;
        if (id_supported && !id_stack_multi && (id_sup_idx < 5'd16)) begin
            if (d_a_source == AS_M_EA) begin
                id_m1_use = 1'b1;
                id_m1_idx = id_sup_idx[3:0];
            end else if ((d_m_source == MS_M_TARGET) ||
                         (d_m_source == MS_M_PLUS_M)) begin
                id_m1_use = 1'b1;
                id_m1_idx = id_sup_idx[3:0];
            end
        end
    end

    logic [ADDR_W-1:0] id_m_target_val;
    always_comb begin
        id_m_target_val = (abi_sup && (id_sup_idx >= 5'd16))
                          ? m_read_any(id_sup_idx)
                          : m_arch[id_m1_idx];
        if ((id_sup_idx < 5'd16) && (fwd_m1_o == FWD_EX))
            id_m_target_val = ex2_m_next;
        else if ((id_sup_idx < 5'd16) && (fwd_m1_o == FWD_WB))
            id_m_target_val = wb_m_next;
    end

    // High (M16..M31) reads bypass the four-bit forwarding network: the only
    // source is arch_regs' high image, which updates at RETIRE.  A younger
    // read of the same high index must therefore wait until every older
    // in-flight writer of that index commits.  Without this, a supervisor
    // `MTJ 020(14)` followed by `ITA 020` reads the stale committed M16.
    wire id_hi_m_read = id_supported && !id_stack_multi &&
                        (id_sup_idx >= 5'd16) &&
                        ((d_a_source == AS_M_EA) ||
                         (d_m_source == MS_M_TARGET) ||
                         (d_m_source == MS_M_PLUS_M));
    wire hi_m_stall =
        id_hi_m_read &&
        ((id_ex_valid_q && id_ex_supported_q &&
          ((ex_m_write_en && (ex_m_write_addr == id_sup_idx)) ||
           (ex_m_write_b_en && (ex_m_write_b_addr == id_sup_idx)))) ||
         (ex2_valid_q && ex2_supported_q &&
          ((ex2_m_write_en_q && (ex2_m_write_addr_q == id_sup_idx)) ||
           (ex2_m_write_b_en_q && (ex2_m_write_b_addr_q == id_sup_idx)))) ||
         (ex_wb_valid_q && ex_wb_supported_q &&
          ((ex_wb_m_write_en_q && (ex_wb_m_write_addr_q == id_sup_idx)) ||
           (ex_wb_m_write_b_en_q && (ex_wb_m_write_b_addr_q == id_sup_idx)))));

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
                              mmu_supervisor;
    wire ex_ext_active = ex_is_ext && !ex_sup_ret_instr &&
                         (id_ex_mmu002_q == 2'd0);
    // Speculative data-read fault for this instruction.  Store-side faults are
    // checked at MEM-WB where the write actually commits.
    wire ex_data_fault = ex_need_read && !wb_stack_live &&
                         !id_ex_dbg_read_kill && data_fault_i;

    // ------------------------------------------------------------------
    // 002 «рег» decode.  Only the architectural MMU/RUU/ГРП addresses are
    // taken over here; the legacy БРЗ write addresses 0..7 (and any other
    // undecoded form) stay on the existing extracode boundary until the
    // write cache lands.  A user-mode 002 is always an illegal instruction.
    // ------------------------------------------------------------------
    assign id_mod_sel = id_ea[7:0];
    always_comb begin
        id_mmu002 = 2'd0;
        if (if_id_valid_q && (id_opcode == OP_MOD) && d_valid &&
            !d_unsupported && !d_trap) begin
            if (!mmu_supervisor) begin
                id_mmu002 = 2'd3;                 // user 002 -> ГРП bit 13
            end else if (((id_mod_sel >= 8'o020) && (id_mod_sel <= 8'o027)) ||
                         ((id_mod_sel >= 8'o030) && (id_mod_sel <= 8'o033)) ||
                         (id_mod_sel == 8'o036) || (id_mod_sel == 8'o037) ||
                         ((id_mod_sel >= 8'o100) && (id_mod_sel <= 8'o137))) begin
                id_mmu002 = 2'd1;                 // RP/RZ/MGRP/GRP/RUU write
            end else if (id_mod_sel == 8'o237) begin
                id_mmu002 = 2'd2;                 // ГРП read into A
            end else if ((id_mod_sel >= 8'o200) && (id_mod_sel <= 8'o207)) begin
                id_mmu002 = 2'd3;                 // БРЗ read: explicit unsupported
            end
        end
    end
    assign id_is_mmu002 = (id_mmu002 != 2'd0);

