    // ---------------------------------------------------------------------
    // Forward declarations for the ID/EX, EX and MEM-WB stage wires.  The
    // ID forwarding muxes read EX/WB results, so these must be declared
    // before the hazard unit on tools that require declaration-before-use.
    // ---------------------------------------------------------------------
    logic              id_ex_valid_q;
    logic [23:0]       id_ex_w_q;
    logic [ADDR_W-1:0] id_ex_k_q;
    logic              id_ex_h_q;
    logic              id_ex_fault_q;
    logic              id_ex_supported_q;
    logic [OPCODE_W-1:0] id_ex_opcode_q;
    logic [ADDR_W-1:0]   id_ex_ea_field_q;
    logic [3:0]          id_ex_reg_q;
    logic                id_ex_fp_active_q;
    logic [4:0]          id_ex_fp_op_q;
    logic                id_ex_extracode_q;
    logic                id_ex_operand_read_q;
    logic                id_ex_write_memory_q;
    logic                id_ex_write_a_q;
    logic                id_ex_write_y_q;
    logic                id_ex_write_r_q;
    logic                id_ex_write_m_q;
    logic                id_ex_write_c_q;
    logic                id_ex_predec_q;
    logic                id_ex_stack_multi_q;
    logic                id_ex_m_target_from_eff_q;
    logic                id_ex_m_target_from_field_q;
    logic                id_ex_branch_q;
    logic [2:0]          id_ex_branch_source_q;
    logic [2:0]          id_ex_alu_op_q;
    logic [2:0]          id_ex_rmode_q;
    logic [2:0]          id_ex_a_source_q;
    logic [3:0]          id_ex_m_source_q;
    logic [2:0]          id_ex_y_source_q;
    logic [ADDR_W-1:0]   id_ex_ea_q;
    logic [ADDR_W-1:0]   id_ex_c_applied_q;
    logic [ADDR_W-1:0]   id_ex_selected_m_q;
    logic [ADDR_W-1:0]   id_ex_m_reg_q;
    logic [ADDR_W-1:0]   id_ex_m_target_q;
    logic [ADDR_W-1:0]   id_ex_m_ea_q;
    logic [WORD_W-1:0]   id_ex_a_q;
    logic [WORD_W-1:0]   id_ex_y_q;
    logic [5:0]          id_ex_r_q;

    // -----------------------------------------------------------------
    // EX1: the combinational stage that follows ID/EX.  It owns the 48-bit
    // logic ALU, the wide condition compares (branch), the M/EA target
    // arithmetic and the operand memory-request intent.  None of these
    // results are forwarded directly any more; they are registered at the
    // EX1/EX2 boundary below.  This is what takes the ALU/condition cone out
    // of the forwarding and redirect paths (M3.1).
    // -----------------------------------------------------------------
    logic [WORD_W-1:0] ex_alu_result;
    logic [ADDR_W-1:0] ex_m_sum_mm;      // M[target] + M[reg] (MS_M_PLUS_M)
    logic [ADDR_W-1:0] ex_m_sum_pc;      // K + 1          (MS_PC)
    logic [ADDR_W-1:0] ex_m_sum_m1;      // M[selected] + 1 (MS_M_PLUS_1)
    logic [4:0]        ex_m_write_addr;
    logic              ex_m_write_en;
    logic [ADDR_W-1:0] ex_m_write_b_next;
    logic [4:0]        ex_m_write_b_addr;
    logic              ex_m_write_b_en;
    logic              ex_write_a;
    logic              ex_write_y;
    logic              ex_write_r;
    logic              ex_is_c_writer;
    logic              ex_is_load;
    logic              ex_need_read;
    logic              ex_read_req;
    logic              ex_read_done_q;
    logic              ex_read_accept;
    logic [WORD_W-1:0] ex_read_data_q;
    logic [WORD_W-1:0] mem_rdata;
    logic              mem_ready;
    logic              ex_is_ext;
    logic              ex_is_fpu;

    // -----------------------------------------------------------------
    // EX1/EX2 register.  This is the new M3.1 pipeline register.  It carries
    // the EX1 result payload plus the operands needed by the EX2 result
    // select.  Forwarding, the branch redirect and MEM-WB all read this
    // register, never the EX1 combinational ALU/condition.
    // -----------------------------------------------------------------
    logic              ex2_valid_q;
    logic [23:0]       ex2_w_q;
    logic [ADDR_W-1:0] ex2_k_q;
    logic              ex2_h_q;
    logic              ex2_fault_q;
    logic              ex2_supported_q;
    logic [OPCODE_W-1:0] ex2_opcode_q;
    logic [ADDR_W-1:0] ex2_ea_field_q;
    logic [ADDR_W-1:0] ex2_ea_q;
    logic [3:0]        ex2_reg_q;
    logic [2:0]        ex2_rmode_q;
    logic              ex2_fp_active_q;
    logic [4:0]        ex2_fp_op_q;
    logic              ex2_extracode_q;
    logic [WORD_W-1:0] ex2_ext_a_q;
    logic              ex2_ext_r_we_q;
    logic [5:0]        ex2_ext_r_q;
    logic              ex2_ext_halt_q;
    logic              ex2_ext_trap_q;
    logic              ex2_ext_unsup_q;
    logic              ex2_ext_vector_q;
    logic [8:0]        ex2_ext_vector_addr_q;
    logic              ex2_ext_skip_q;
    logic              ex2_write_a_q;
    logic              ex2_write_y_q;
    logic              ex2_write_r_q;
    logic              ex2_write_c_q;
    logic              ex2_stack_q;
    logic              ex2_operand_read_q;
    logic              ex2_is_load_q;
    logic              ex2_branch_take_q;
    logic [ADDR_W-1:0] ex2_branch_addr_q;
    logic [4:0]        ex2_m_write_addr_q;
    logic              ex2_m_write_en_q;
    logic [4:0]        ex2_m_write_b_addr_q;
    logic [ADDR_W-1:0] ex2_m_write_b_next_q;
    logic              ex2_m_write_b_en_q;
    logic              ex2_store_q;
    logic [ADDR_W-1:0] ex2_store_addr_q;
    logic [WORD_W-1:0] ex2_store_data_q;
    logic [WORD_W-1:0] ex2_operand_q;
    logic [2:0]        ex2_a_source_q;
    logic [2:0]        ex2_y_source_q;
    logic [3:0]        ex2_m_source_q;
    logic [2:0]        ex2_alu_op_q;
    logic              ex2_predec_q;
    logic [WORD_W-1:0] ex2_a_q;
    logic [WORD_W-1:0] ex2_y_q;
    logic [5:0]        ex2_r_q;
    logic [ADDR_W-1:0] ex2_selected_m_q;
    logic [ADDR_W-1:0] ex2_m_reg_q;
    logic [ADDR_W-1:0] ex2_m_target_q;
    logic [ADDR_W-1:0] ex2_m_ea_q;
    logic [ADDR_W-1:0] ex2_c_applied_q;
    logic [WORD_W-1:0] ex2_alu_result_q;
    logic [ADDR_W-1:0] ex2_m_sum_mm_q;
    logic [ADDR_W-1:0] ex2_m_sum_pc_q;
    logic [ADDR_W-1:0] ex2_m_sum_m1_q;

    // EX2 result-select outputs (combinational from the EX1/EX2 register).
    // They feed the ID forwarding muxes and are latched into EX/MEM-WB.
    logic [WORD_W-1:0] ex2_a_next;
    logic [WORD_W-1:0] ex2_y_next;
    logic [5:0]        ex2_r_next;
    logic [ADDR_W-1:0] ex2_m_next;
    logic              ex2_ext_hold;      // extracode still owns the fetch stream
    logic              ex2_ext_redirect;

    // Extracode boundary wires.  besm6_extracode owns the req/done ABI state;
    // the pipeline only starts it in EX, holds EX until it finishes, and
    // commits its result in MEM-WB.
    logic              ext_busy;
    logic              ext_done;
    logic              ext_halt;
    logic              ext_trap;
    logic              ext_unsup;
    logic              ext_a_we;
    logic [WORD_W-1:0] ext_a_result;
    logic              ext_r_we;
    logic [5:0]        ext_r_result;
    logic              ext_m14_we;
    logic              ext_vector_valid;
    logic [8:0]        ext_vector_addr;
    logic              ext_supervisor;
    logic              ex_ext_hold;
    logic              ex_ext_redirect;

    logic              ex_wb_valid_q;
    logic [23:0]       ex_wb_w_q;
    logic [ADDR_W-1:0] ex_wb_k_q;
    logic              ex_wb_h_q;
    logic              ex_wb_fault_q;
    logic              ex_wb_supported_q;
    logic [OPCODE_W-1:0] ex_wb_opcode_q;
    logic [ADDR_W-1:0]   ex_wb_ea_field_q;
    logic [ADDR_W-1:0]   ex_wb_ea_q;
    logic [3:0]          ex_wb_reg_q;
    logic                ex_wb_write_a_q;
    logic                ex_wb_write_y_q;
    logic                ex_wb_write_r_q;
    logic                ex_wb_write_c_q;
    logic                ex_wb_stack_q;

    logic [4:0]          ex_wb_m_write_addr_q;
    logic                ex_wb_m_write_en_q;
    logic [4:0]          ex_wb_m_write_b_addr_q;
    logic [ADDR_W-1:0]   ex_wb_m_write_b_next_q;
    logic                ex_wb_m_write_b_en_q;
    logic                ex_wb_store_q;
    logic [ADDR_W-1:0]   ex_wb_store_addr_q;
    logic [WORD_W-1:0]   ex_wb_store_data_q;
    logic                ex_wb_store_accepted_q;
    logic                ex_wb_branch_take_q;
    logic [ADDR_W-1:0]   ex_wb_branch_addr_q;
    logic                ex_wb_load_q;
    logic [WORD_W-1:0]   ex_wb_operand_q;
    logic [2:0]          ex_wb_a_source_q;
    logic [2:0]          ex_wb_y_source_q;
    logic [2:0]          ex_wb_alu_op_q;
    logic [2:0]          ex_wb_rmode_q;
    logic                ex_wb_fp_active_q;
    logic [4:0]          ex_wb_fp_op_q;
    logic                ex_wb_extracode_q;
    logic [WORD_W-1:0]   ex_wb_ext_a_q;
    logic                ex_wb_ext_r_we_q;
    logic [5:0]          ex_wb_ext_r_q;
    logic                ex_wb_ext_halt_q;
    logic                ex_wb_ext_trap_q;
    logic                ex_wb_ext_unsup_q;
    logic                ex_wb_ext_vector_q;
    logic [8:0]          ex_wb_ext_vector_addr_q;
    logic                ex_wb_ext_skip_q;
    logic [WORD_W-1:0]   ex_wb_a_q;
    logic [WORD_W-1:0]   ex_wb_a_next_q;
    logic [WORD_W-1:0]   ex_wb_y_next_q;
    logic [5:0]          ex_wb_r_next_q;
    logic [ADDR_W-1:0]   ex_wb_m_next_q;

    logic [WORD_W-1:0] wb_alu_result;
    logic [WORD_W-1:0] wb_operand;
    logic [WORD_W-1:0] wb_a_next;
    logic [WORD_W-1:0] wb_y_next;
    logic [5:0]        wb_r_next;
    logic [ADDR_W-1:0] wb_m_next;
    logic [ADDR_W-1:0] wb_c_next;
    logic [ADDR_W-1:0] wb_c_value;
    logic              wb_c_write_actual;
    logic [96:0]       wb_fpu_res;
    logic [5:0]        wb_fpu_r_xform;
    logic [5:0]        wb_fpu_r_in;
    logic [5:0]        wb_ext_r_next;

    // Retimed FPU unit handshake.  The unit owns the long DIV/PACK/UNPACK/
    // COUNT/ANX loops; MEM-WB holds the owning instruction until it reports a
    // completed result.  Fast operations (add/sub/mul/exp/misc) still finish
    // through the one-cycle fast path, but their result is registered so a
    // completion/fault hold cannot lose it.
    logic              fpu_issue_ready;
    logic              fpu_result_valid;
    logic              fpu_busy;
    logic [96:0]       fpu_result;
    wire               wb_fpu_instr;
    wire               fpu_issue;
    wire               fpu_ack;
    wire               fpu_abort;
    wire               fpu_pending;
    wire               wb_fpu_ready;

    // MEM-WB two-step stack sequence (STX/XTS/ITS/STI).
    logic [1:0]        stk_step_q;
    logic              stk_gap_q;
    logic              stk_done_q;
    logic [WORD_W-1:0] stk_operand_q;
    logic              wb_stk_do_write;
    logic              wb_stk_do_read;
    logic              wb_stk_last;
    logic [ADDR_W-1:0] wb_stk_addr;
    logic [WORD_W-1:0] wb_stk_wdata;
    logic              wb_stk_fire;
    logic              wb_stack_live;
    logic              wb_stack_busy;
    logic              stack_id_hold;

    logic              fatal_q;
    logic              halted_q;
    logic              fault_q;
    // Forward declarations for MEM-WB control referenced by earlier stages.
    wire               retire;
    wire               wb_ext_vector;
    wire               wb_sup_ret;
    wire               halt_flush;
    wire               fault_flush;
    wire               ex_hold;
    wire               wb_hold;
    wire               ex_mem_hold;
    logic              wb_sec_stall;
    wire               stall_if_total;

    // Supervisor/vector classification and the arithmetic intercept.
    logic [1:0]        sup_mode;
    logic [14:0]       sup_saved_flags;
    logic [14:0]       sup_m26;
    logic [14:0]       sup_m27;
    logic [14:0]       sup_status;
    logic              sup_ret_take;
    logic              id_sup_ret_instr;
    logic              ex_sup_ret_instr;
    // The pipeline normally advances architectural K/H on RETIRE, while the
    // golden core advances at PVR.  A vector-entering extracode needs the
    // EnterExtracode save to see the next-sequential K/H image (M26 = K+1 for
    // either half).  Such an instruction spends one extra cycle in MEM-WB:
    // the first edge advances K/H, the RETIRE edge then saves M26 from that
    // next-sequential image and suppresses the ordinary advance.
    logic              vec_entry_wait_q;
    logic              vec_entry_pre_q;
    wire               ex_ext_vector_entering_wb;
    wire               arch_fetch_capture;
    logic              intercept_pending_q;
    logic              wb_intercept_div_zero;
    logic              wb_intercept_overflow;
    logic              wb_intercept_cond;
    logic              wb_intercept_take;

    // Native interrupt state, following the golden core exactly.
    logic              irq_level_q;
    logic              irq_pending_q;
    logic              irq_ack_q;
    logic              irq_active_q;
    logic              irq_return_h_q;
    logic [ADDR_W-1:0] irq_return_k_q;
    logic              irq_block;
    logic              irq_take;

    // Debug-watch owner (C# ProcessorDebugWatch).  Arm fields arrive with the
    // E67 completion; one fetch or CPU memory transaction can hit, abort the
    // watched instruction and redirect to cont.
    logic              dbg_fetch_armed_q;
    logic              dbg_mem_armed_q;
    logic [1:0]        dbg_mem_mode_q;
    logic [ADDR_W-1:0] dbg_fetch_addr_q;
    logic [ADDR_W-1:0] dbg_mem_addr_q;
    logic [ADDR_W-1:0] dbg_fetch_cont_q;
    logic [ADDR_W-1:0] dbg_mem_cont_q;
    logic [ADDR_W-1:0] dbg_prev_abort_q;
    logic              dbg_pending_q;
    logic [ADDR_W-1:0] dbg_pending_addr_q;

    logic              dbg_fetch_hit;
    logic              dbg_mem_hit;
    logic              dbg_stack_hit;
    logic              dbg_abort_commit;
    logic [ADDR_W-1:0] dbg_abort_addr;
    logic              wb_dbg_arm_branch;
    logic              dbg_hold_c_active;
    logic              ex_wb_operand_read_q;
    logic              id_ex_dbg_read_kill;

    // IRQ is accepted one cycle after a one-cycle K/H pre-advance so that the
    // besm6_arch_regs save (M27 = k_o, M23[8] = h_o) sees exactly the golden
    // next-sequential image.  The flag stays set while the instruction is held
    // in MEM-WB so a pre-advance is never repeated.
    logic              irq_pre_q;
    logic              irq_pre_hold;
    logic              irq_wants;
    wire [ADDR_W-1:0]  irq_next_k;
    wire               irq_next_h;
    wire               wb_sup_ret_candidate;
    wire               wb_unsupported_hit;
    wire               wb_data_fault;
    wire               wb_fault_hit;

    // Intentionally unobserved decoder/ALU/arch_regs outputs.  The pipeline
    // uses the architectural state ports, but the submodules also expose
    // observability/status pins that the pipeline does not consume.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [3:0]  unused_alu_flags_ex;
    logic [3:0]  unused_alu_flags_wb;
    logic [3:0]  unused_alu_hi_ex;
    logic [3:0]  unused_alu_hi_wb;
    logic [14:0] unused_ea;
    logic [23:0] unused_w;
    logic [3:0]  unused_reg_observed;
    logic [14:0] unused_ext_return_k;
    logic        unused_ext_return_h;
    logic        unused_ext_privileged;
    /* verilator lint_on UNUSEDSIGNAL */

    // ---------------------------------------------------------------------
    // Real BESM-6 RP/RZ MMU integration (MMU_RP_ENABLE).
    //
    // PSW is modelled as the 15-bit M[021] image with the architectural reset
    // value: БлП (bit 0), БлЗ (bit 1), ПоП (bit 2), ПоК (bit 3) and БлПр
    // (bit 13) set, RP/RZ zero, supervisor.  RUU is the 9-bit mode register
    // (РежЭ = bit 2, РежПр = bit 3); reset = РежЭ (supervisor/Extracode), as
    // on the real machine.  Thus data is unmapped and unprotected and fetch is
    // always physical until software programs otherwise.
    // ---------------------------------------------------------------------
    logic [14:0]       psw_q;
    logic [8:0]        ruu_q;
    logic [5:0]        ruu_ctrl_q;      // 002 0100..0137 control bits
    logic [47:0]       grp_q;
    logic [47:0]       mgrp_q;
    logic [14:0]       spsw_q;          // saved PSW/supervisor + NEXT_RK/RIGHT
    logic [14:0]       mmu_eret_q;      // next-instruction return word
    logic              mmu_eret_valid_q;
    logic              mmu_trap_q;      // sticky "a trap was taken"
    logic [1:0]        mmu_fault_kind_q;
    logic [4:0]        mmu_fault_page_q;
    logic              fetch_prot_pending_q;
    logic [4:0]        fetch_prot_page_q;
    logic [14:0]       fetch_prot_k_q;
    logic              fetch_prot_h_q;
    logic              stk_mmu_fault_q;
    logic [4:0]        stk_mmu_page_q;

    wire               mmu_supervisor;
    wire [16:0]        mmu_fetch_paddr;
    wire               mmu_fetch_fault;
    wire [1:0]         mmu_fetch_kind;
    wire [4:0]         mmu_fetch_page;
    wire [16:0]        mmu_data_paddr;
    wire               mmu_data_fault;
    wire [1:0]         mmu_data_kind;
    wire [4:0]         mmu_data_page;
    wire               mmu_reg_we;
    wire [5:0]         mmu_reg_sel;
    wire [47:0]        mmu_reg_data;
    wire               mmu_trap_entry;
    wire [14:0]        mmu_trap_vector;
    wire               mmu_store_fault;
    wire               mmu_stack_fault;
    wire               wb_mmu_fault;
    wire               wb_mmu_ill;
    wire               mmu002_redirect;
    wire               mmu002_grp_read_commit;
    wire               fetch_stop;
    wire               pipe_drained;
    wire [14:0]        mmu_next_k;
    wire               mmu_next_h;

    // 002 «рег» tag carried down the pipeline:
    //   0 = not an intercepted 002 (legacy extracode boundary)
    //   1 = RP/RZ/MGRP/GRP/RUU-control write
    //   2 = 0237 ГРП read into A
    //   3 = explicit unsupported (BRZ read or user-mode 002) -> illegal trap
    logic [1:0]        id_mmu002;
    logic              id_is_mmu002;
    logic [7:0]        id_mod_sel;
    logic [1:0]        id_ex_mmu002_q;
    logic [1:0]        ex2_mmu002_q;
    logic [1:0]        ex_wb_mmu002_q;

    // Precise data-side MMU fault tags.
    logic              ex_mmu_read_fault_q;
    logic [4:0]        ex_mmu_read_page_q;
    logic              ex2_mmu_fault_q;
    logic [1:0]        ex2_mmu_kind_q;
    logic [4:0]        ex2_mmu_page_q;
    logic              ex_wb_mmu_fault_q;
    logic [1:0]        ex_wb_mmu_kind_q;
    logic [4:0]        ex_wb_mmu_page_q;
    wire               ex_mmu_read_fault_accept;

    // Single data-port transaction identity (assigned in ex_wb.svh).
    wire               mem_req_pending;
    wire               mem_write_pending;
    wire [ADDR_W-1:0]  mem_addr_sel;
    wire               mmu_data_is_write;
    wire               port_stack;
    wire               port_store;
    wire               port_read;
    wire               port_is_stack;
    wire               port_mmu_fault;

    // Saved RUU supervisor bits (РежЭ | РежПр).

    // ---------------------------------------------------------------------
    // ABI gate: architectural supervisor register file / PSW writes.
    // ---------------------------------------------------------------------
    // The bare pipeline core keeps the legacy 16-register behaviour for the
    // lockstep/ISA/random harnesses (their reference golden core has no 32-
    // register file).  The real machine, the SoC and the ABI tests assert
    // kernel_abi_i, which enables the 5-bit supervisor index (M16..M31) and
    // the VTM/UTM reg=0 PSW write.  This is an ABI feature gate, not a
    // translation bypass: the MMU itself is always the real one.
    wire               abi_sup;
    wire [14:0]        psw_arch;
    logic              psw_we;
    logic [14:0]        psw_next;
    logic              psw_saved_valid_q;
    logic              mmu_fault_entry_valid_q;
    wire [14:0]        hw_irq_flags;
    wire [14:0]        hw_ext_flags;
    wire [14:0]        spsw_on_irq;
    wire [14:0]        spsw_on_ext;
    wire               wb_m_write_23;
    wire               wb_m_write_b_23;
    wire               psw_vtm_commit;
    wire               psw_index_commit;
    wire               psw_redirect;
    wire [4:0]         id_m_idx;
    logic [4:0]         id_ex_m_idx_q;
    wire [239:0]       arch_m_hi_flat;
    logic [14:0]       m_hi_arch [16:31];
    logic [1:0]        mmu_reset_cnt_q;
    wire               mmu_alive;

    /* verilator lint_off UNUSEDSIGNAL */
    logic [ADDR_W-1:0] unused_fetch_vaddr;
    /* verilator lint_on UNUSEDSIGNAL */
